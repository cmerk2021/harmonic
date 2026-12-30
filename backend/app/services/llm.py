"""OpenAI-compatible LLM access + a robust tool-calling loop."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Protocol

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class LLMNotConfigured(LLMError):
    pass


@dataclass
class LLMSettings:
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.7
    tagging_model: str = ""

    @classmethod
    def from_settings(cls, s: dict[str, Any]) -> "LLMSettings":
        return cls(s.get("llm_base_url") or "", s.get("llm_api_key") or "", s.get("llm_model") or "",
                   float(s.get("llm_temperature") or 0.7), s.get("tagging_model") or "")


class ChatBackend(Protocol):
    async def chat(self, messages: list[dict[str, Any]], *, tools: Optional[list[dict[str, Any]]] = None,
                   json_mode: bool = False, model: Optional[str] = None, temperature: Optional[float] = None) -> dict[str, Any]:
        """Return an assistant message dict: {role, content, tool_calls?:[{id, function:{name, arguments}}]}"""
        ...


class OpenAIBackend:
    def __init__(self, cfg: LLMSettings):
        if not cfg.base_url or not cfg.model:
            raise LLMNotConfigured("The LLM is not configured. An admin must set the base URL and model in Settings.")
        from openai import AsyncOpenAI

        self.cfg = cfg
        self.client = AsyncOpenAI(base_url=cfg.base_url, api_key=cfg.api_key or "not-needed", timeout=300, max_retries=2)

    async def chat(self, messages, *, tools=None, json_mode=False, model=None, temperature=None):  # type: ignore[no-untyped-def]
        kwargs: dict[str, Any] = {
            "model": model or self.cfg.model,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            resp = await self.client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            if json_mode and "response_format" in str(exc).lower():
                kwargs.pop("response_format", None)
                resp = await self.client.chat.completions.create(**kwargs)
            else:
                raise LLMError(f"LLM request failed: {exc}") from exc
        if not resp.choices:
            raise LLMError("LLM returned no choices")
        msg = resp.choices[0].message
        out: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            out["tool_calls"] = [
                {"id": tc.id or f"call_{i}", "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                for i, tc in enumerate(msg.tool_calls)
            ]
        return out

    async def generate_image(self, prompt: str, base_url: str, api_key: str, model: str) -> bytes:
        import base64

        from openai import AsyncOpenAI

        c = AsyncOpenAI(base_url=base_url or self.cfg.base_url, api_key=api_key or self.cfg.api_key or "x", timeout=300)
        r = await c.images.generate(model=model, prompt=prompt, size="1024x1024", n=1)
        d = r.data[0]
        if getattr(d, "b64_json", None):
            return base64.b64decode(d.b64_json)
        if getattr(d, "url", None):
            import httpx

            async with httpx.AsyncClient(timeout=120) as h:
                return (await h.get(d.url)).content
        raise LLMError("Image API returned no image")


# --------------------------------------------------------------- JSON parsing

def parse_json_loose(text: str) -> Any:
    """Parse JSON from LLM output, tolerating code fences / leading prose / trailing commas."""
    if text is None:
        raise ValueError("empty")
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = t.find(opener), t.rfind(closer)
        if start != -1 and end > start:
            chunk = t[start : end + 1]
            chunk = re.sub(r",\s*([}\]])", r"\1", chunk)
            try:
                return json.loads(chunk)
            except json.JSONDecodeError:
                continue
    raise ValueError("Could not parse JSON from model output")


# --------------------------------------------------------------- tool loop

@dataclass
class ToolResult:
    content: Any
    done: bool = False  # True ends the loop successfully (accepted submission)
    error: bool = False


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Awaitable[ToolResult]]
    summarize: Optional[Callable[[dict[str, Any]], str]] = None

    def spec(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


@dataclass
class LoopOutcome:
    final: Any
    rounds: int
    messages: list[dict[str, Any]] = field(default_factory=list)


class ToolLoopError(LLMError):
    pass


def _validate_args(tool: Tool, args: Any) -> Optional[str]:
    """Lightweight JSON-schema validation (required + basic types)."""
    if not isinstance(args, dict):
        return "Arguments must be a JSON object."
    props = tool.parameters.get("properties", {})
    for req in tool.parameters.get("required", []):
        if req not in args or args[req] is None:
            return f"Missing required argument '{req}'."
    tmap = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
    for k, v in list(args.items()):
        if k not in props or v is None:
            continue
        t = props[k].get("type")
        if isinstance(t, list):
            continue
        py = tmap.get(t)
        if py is None:
            continue
        if t == "integer" and isinstance(v, float) and v.is_integer():
            args[k] = int(v)
            continue
        if t in ("integer", "number") and isinstance(v, str):
            try:
                args[k] = int(v) if t == "integer" else float(v)
                continue
            except ValueError:
                return f"Argument '{k}' must be a {t}."
        if t == "array" and isinstance(v, str):
            # some models send arrays as JSON strings or a single value
            try:
                parsed = json.loads(v)
                args[k] = parsed if isinstance(parsed, list) else [parsed]
            except json.JSONDecodeError:
                args[k] = [v]
            continue
        if t == "boolean" and isinstance(v, str):
            args[k] = v.lower() in ("true", "1", "yes")
            continue
        if not isinstance(v, py) or (t in ("integer", "number") and isinstance(v, bool)):
            return f"Argument '{k}' must be of type {t}."
    return None


async def run_tool_loop(
    backend: ChatBackend,
    messages: list[dict[str, Any]],
    tools: list[Tool],
    *,
    max_rounds: int = 15,
    on_event: Optional[Callable[[str], Any]] = None,
    nudge_tool: str = "submit_playlist",
    model: Optional[str] = None,
) -> LoopOutcome:
    """Run chat <-> tools until a tool returns done=True. Bounded by ``max_rounds``."""
    by_name = {t.name: t for t in tools}
    specs = [t.spec() for t in tools]
    no_tool_streak = 0
    for rnd in range(1, max_rounds + 1):
        msg = await backend.chat(messages, tools=specs, model=model)
        calls = msg.get("tool_calls") or []
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        if not calls:
            no_tool_streak += 1
            # Some models emit the "tool call" as JSON text; try to salvage.
            salvaged = _salvage_text_call(msg.get("content") or "", by_name)
            if salvaged:
                calls = [salvaged]
                messages[-1]["tool_calls"] = calls
            else:
                if no_tool_streak >= 3:
                    raise ToolLoopError("The model stopped calling tools without submitting a result. "
                                        "It may not support tool calling well — try a different model.")
                messages.append({"role": "user", "content": f"You must use the tools. When finished, call `{nudge_tool}`."})
                continue
        no_tool_streak = 0
        finished: Optional[ToolResult] = None
        for call in calls:
            fn = call.get("function", {})
            name = fn.get("name", "")
            raw = fn.get("arguments") or "{}"
            tool = by_name.get(name)
            if tool is None:
                result = ToolResult({"error": f"Unknown tool '{name}'. Available: {sorted(by_name)}"}, error=True)
            else:
                try:
                    args = raw if isinstance(raw, dict) else parse_json_loose(raw) if raw.strip() else {}
                except ValueError:
                    args = None
                err = "Arguments were not valid JSON." if args is None else _validate_args(tool, args)
                if err:
                    result = ToolResult({"error": err}, error=True)
                else:
                    if on_event and tool.summarize:
                        try:
                            on_event(tool.summarize(args))
                        except Exception:  # noqa: BLE001
                            pass
                    try:
                        result = await tool.handler(args)
                    except Exception as exc:  # noqa: BLE001
                        log.exception("tool %s failed", name)
                        result = ToolResult({"error": f"Tool failed: {exc}"}, error=True)
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "name": name,
                             "content": json.dumps(result.content, default=str, separators=(",", ":"))})
            if result.done:
                finished = result
        if finished is not None:
            return LoopOutcome(finished.content, rnd, messages)
    raise ToolLoopError(f"The model did not produce a valid result within {max_rounds} tool rounds. "
                        "Try again, simplify the request, or raise 'max tool rounds' in Settings.")


def _salvage_text_call(text: str, by_name: dict[str, Tool]) -> Optional[dict[str, Any]]:
    if not text or "{" not in text:
        return None
    try:
        obj = parse_json_loose(text)
    except ValueError:
        return None
    if isinstance(obj, dict):
        name = obj.get("name") or obj.get("tool") or obj.get("function")
        args = obj.get("arguments") or obj.get("parameters") or obj.get("args")
        if isinstance(name, str) and name in by_name and isinstance(args, (dict, str)):
            return {"id": "salvaged", "type": "function",
                    "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
    return None


async def test_connection(backend: OpenAIBackend) -> dict[str, Any]:
    """Checks basic chat and tool calling support."""
    out: dict[str, Any] = {"chat": False, "tools": False, "message": ""}
    try:
        r = await backend.chat([{"role": "user", "content": "Reply with the single word: pong"}], temperature=0)
        out["chat"] = True
        out["reply"] = (r.get("content") or "")[:100]
    except Exception as exc:  # noqa: BLE001
        out["message"] = f"Chat failed: {exc}"
        return out
    spec = [{"type": "function", "function": {"name": "get_weather", "description": "Get weather for a city",
             "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]
    try:
        r = await backend.chat([{"role": "user", "content": "What's the weather in Paris? Use the tool."}], tools=spec, temperature=0)
        calls = r.get("tool_calls") or []
        if calls and calls[0]["function"]["name"] == "get_weather":
            out["tools"] = True
            out["message"] = "Connected. Chat and tool calling both work."
        else:
            out["message"] = ("Connected, but the model did NOT make a tool call. Harmonic needs tool calling "
                              "for playlist building — pick a model that supports function calling.")
    except Exception as exc:  # noqa: BLE001
        out["message"] = f"Chat works but tool calling failed: {exc}. This model/server may not support tools."
    return out
