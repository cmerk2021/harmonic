import pytest

from app.db import session_scope
from app.models import PlaylistHistory
from app.services import builder
from app.services.jobs import JobControl, manager
from app.services.llm import Tool, ToolLoopError, ToolResult, parse_json_loose, run_tool_loop

from .conftest import ScriptedLLM


def test_parse_json_loose():
    assert parse_json_loose('```json\n{"a": 1,}\n```') == {"a": 1}
    assert parse_json_loose('Sure! {"songs": [1,2]} hope that helps') == {"songs": [1, 2]}
    with pytest.raises(ValueError):
        parse_json_loose("nope")


async def test_loop_returns_errors_to_model_and_converges():
    calls = []

    async def h(a):
        calls.append(a)
        if a["n"] < 2:
            return ToolResult({"error": "too small"}, error=True)
        return ToolResult({"ok": a["n"]}, done=True)

    tool = Tool("submit", "x", {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}, h)
    llm = ScriptedLLM([
        [("submit", "{not json")],          # invalid JSON
        [("submit", {})],                    # missing arg
        [("bogus", {})],                     # unknown tool
        "let me think",                      # no tool call -> nudge
        [("submit", {"n": "1"})],            # coerced, handler error
        [("submit", {"n": 3})],
    ])
    out = await run_tool_loop(llm, [{"role": "user", "content": "go"}], [tool], max_rounds=10, nudge_tool="submit")
    assert out.final == {"ok": 3}
    assert [c["n"] for c in calls] == [1, 3]
    tool_msgs = [m["content"] for m in out.messages if m["role"] == "tool"]
    assert "not valid JSON" in tool_msgs[0] and "Missing required" in tool_msgs[1] and "Unknown tool" in tool_msgs[2]


async def test_loop_caps_rounds():
    tool = Tool("t", "x", {"type": "object", "properties": {}}, lambda a: _never())
    llm = ScriptedLLM([[("t", {})]] * 10)
    with pytest.raises(ToolLoopError, match="within 3"):
        await run_tool_loop(llm, [], [tool], max_rounds=3)


async def _never():
    return ToolResult({"ok": True})


async def test_salvages_text_tool_call():
    async def h(a):
        return ToolResult(a, done=True)
    tool = Tool("submit", "x", {"type": "object", "properties": {"x": {"type": "integer"}}}, h)
    llm = ScriptedLLM(['{"name": "submit", "arguments": {"x": 5}}'])
    out = await run_tool_loop(llm, [], [tool])
    assert out.final == {"x": 5}


async def test_build_job_with_mocked_llm(seeded, monkeypatch):
    """Full Create flow: search -> invalid submit (invented id) -> flow feedback -> accepted."""
    from app.db import session_scope as ss
    from app.models import User

    with ss() as db:
        u = User(username="alice", enc_password="x", is_admin=True)
        db.add(u)
        db.flush()
        uid = u.id

    script = [
        [("search_songs", {"genres": ["house"], "bpm_min": 118, "bpm_max": 130})],
        [("submit_playlist", {"name": "House", "song_ids": ["1", "7", "FAKE"]})],
        [("submit_playlist", {"name": "House", "song_ids": ["1", "4", "7"]})],   # 4 is a 170bpm dnb track -> rough flow
        [("submit_playlist", {"name": "House Party", "description": "Warm house.", "song_ids": ["1", "7", "2"]})],
    ]
    llm = ScriptedLLM(script)
    monkeypatch.setattr(builder, "BACKEND_FACTORY", lambda st: llm)
    jid = manager.create("build", {})
    ctl = JobControl(jid)
    res = await builder.run_build(ctl, {"user_id": uid, "mode": "create", "description": "house", "target_count": 3,
                                        "optimize_flow": True, "generate_cover": False, "discovery": 0.5})
    tool_msgs = [m["content"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert any("FAKE" in t and "Unknown song ids" in t for t in tool_msgs)
    assert any("rough_transitions" in t for t in tool_msgs)
    with session_scope() as db:
        h = db.get(PlaylistHistory, res["history_id"])
        assert h.tracks == ["1", "7", "2"] and h.name == "House Party" and h.status == "draft"
        assert len(h.transitions) == 2


async def test_build_flow_off_shuffles_and_skips_flow_check(seeded, monkeypatch):
    from app.models import User

    with session_scope() as db:
        u = User(username="z", enc_password="x")
        db.add(u)
        db.flush()
        uid = u.id
    llm = ScriptedLLM([[("submit_playlist", {"name": "Mix", "song_ids": ["1", "4", "5"]})]])
    monkeypatch.setattr(builder, "BACKEND_FACTORY", lambda st: llm)
    ctl = JobControl(manager.create("build", {}))
    res = await builder.run_build(ctl, {"user_id": uid, "mode": "create", "description": "x", "target_count": 3,
                                        "optimize_flow": False, "generate_cover": False})
    with session_scope() as db:
        assert sorted(db.get(PlaylistHistory, res["history_id"]).tracks) == ["1", "4", "5"]
    assert "does NOT matter" in llm.seen[0][0]["content"]


def test_interleave():
    assert builder.interleave(["a", "b", "c", "d"], ["x", "y"]) == ["a", "b", "x", "c", "y", "d"]
    assert builder.interleave([], ["x"]) == ["x"]


async def test_build_with_duration_range_uses_measure_tool(seeded, monkeypatch):
    from app.models import User

    with session_scope() as db:
        u = User(username="dur", enc_password="x")
        db.add(u)
        db.flush()
        uid = u.id
    llm = ScriptedLLM([
        [("measure_playlist", {"song_ids": ["1", "7"]})],
        [("submit_playlist", {"name": "Short", "song_ids": ["1", "7"]})],          # 400 s: too short
        [("submit_playlist", {"name": "Long", "song_ids": ["1", "7", "2", "3"]})],  # 800 s: in range
    ])
    monkeypatch.setattr(builder, "BACKEND_FACTORY", lambda st: llm)
    ctl = JobControl(manager.create("build", {}))
    res = await builder.run_build(ctl, {"user_id": uid, "mode": "create", "description": "x", "min_minutes": 12, "max_minutes": 15,
                                        "optimize_flow": False, "generate_cover": False})
    assert "between 12 and 15 minutes" in llm.seen[0][1]["content"]
    tool_msgs = [m["content"] for m in llm.seen[-1] if m["role"] == "tool"]
    assert '"status":"too short"' in tool_msgs[0] and '"seconds_to_add_min":320' in tool_msgs[0]
    assert "Add about" in tool_msgs[1]
    with session_scope() as db:
        assert len(db.get(PlaylistHistory, res["history_id"]).tracks) == 4
