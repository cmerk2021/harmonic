import { FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { useToast } from "../components/Toast";
import { ErrorBox, Loading, PageHeader, Spinner, Toggle } from "../components/ui";

type S = Record<string, any>;

function Field({ k, label, s, set, type = "text", hint, step }: { k: string; label: string; s: S; set: (k: string, v: any) => void; type?: string; hint?: string; step?: number }) {
  return (
    <div>
      <label className="label" htmlFor={k}>
        {label}
      </label>
      <input
        id={k}
        className="input"
        type={type}
        step={step}
        value={s[k] ?? ""}
        autoComplete="off"
        onChange={(e) => set(k, type === "number" ? (e.target.value === "" ? "" : +e.target.value) : e.target.value)}
      />
      {hint && <p className="mt-1 text-xs muted">{hint}</p>}
    </div>
  );
}

export default function SettingsPage() {
  const toast = useToast();
  const [s, setS] = useState<S | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<{ chat: boolean; tools: boolean; message: string; tagging_model?: string } | null>(null);
  useEffect(() => {
    api<S>("/api/settings")
      .then(setS)
      .catch((e) => setErr(e.message));
  }, []);
  if (err) return <ErrorBox error={err} />;
  if (!s) return <Loading />;
  const set = (k: string, v: any) => setS({ ...s, [k]: v });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      setS(await api<S>("/api/settings", { method: "PUT", body: s }));
      toast("success", "Settings saved");
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setSaving(false);
    }
  };
  const runTest = async () => {
    setTesting(true);
    setTest(null);
    try {
      setTest(await api("/api/settings/test-llm", { body: s }));
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setTesting(false);
    }
  };
  return (
    <form onSubmit={save} className="space-y-6">
      <PageHeader
        title="Settings"
        subtitle="Admin only. Secrets are encrypted at rest and never shown in full."
        actions={
          <button className="btn-primary" disabled={saving}>
            {saving && <Spinner className="h-4 w-4" />} Save settings
          </button>
        }
      />
      <section className="card space-y-4">
        <h2 className="text-lg font-bold">LLM (OpenAI-compatible)</h2>
        <p className="text-sm muted">Works with OpenAI, OpenRouter, Ollama (http://host:11434/v1), LM Studio, vLLM and others. The model must support tool/function calling.</p>
        <div className="grid gap-4 md:grid-cols-2">
          <Field k="llm_base_url" label="Base URL" s={s} set={set} hint="e.g. https://api.openai.com/v1" />
          <Field k="llm_api_key" label="API key" s={s} set={set} type="password" />
          <Field k="llm_model" label="Model" s={s} set={set} hint="e.g. gpt-4o-mini, qwen2.5:14b" />
          <Field k="tagging_model" label="Tagging model (optional)" s={s} set={set} hint="Cheaper model for bulk song tagging. Falls back to the main model." />
          <Field k="llm_temperature" label="Temperature" s={s} set={set} type="number" step={0.1} />
          <Field k="max_tool_rounds" label="Max tool-call rounds" s={s} set={set} type="number" />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-secondary" onClick={runTest} disabled={testing}>
            {testing && <Spinner className="h-4 w-4" />} Test connection
          </button>
          {test && (
            <div role="status" className={`rounded-xl px-3 py-2 text-sm ${test.chat && test.tools ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" : "bg-red-500/15 text-red-700 dark:text-red-300"}`}>
              Chat {test.chat ? "✓" : "✗"} · Tool calling {test.tools ? "✓" : "✗"} — {test.message}
              {test.tagging_model && <> · Tagging model: {test.tagging_model}</>}
            </div>
          )}
        </div>
      </section>

      <section className="card space-y-4">
        <h2 className="text-lg font-bold">Learning</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <Field k="learn_concurrency" label="Analysis concurrency" s={s} set={set} type="number" hint="Songs analyzed in parallel. Each worker needs ~1.3 GB RAM; capped automatically to fit the container." />
          <Field k="tag_batch_size" label="LLM tagging batch size" s={s} set={set} type="number" />
          <Field k="sync_interval_hours" label="Sync interval (hours)" s={s} set={set} type="number" hint="0 disables scheduled sync" />
        </div>
        <Field k="lastfm_api_key" label="Last.fm API key (optional)" s={s} set={set} type="password" />
        <Toggle checked={!!s.musicbrainz_enabled} onChange={(v) => set("musicbrainz_enabled", v)} label="Use MusicBrainz tags" hint="Rate limited to 1 request/second." />
        <Toggle checked={!!s.audio_analysis_enabled} onChange={(v) => set("audio_analysis_enabled", v)} label="Audio analysis (Essentia)" hint="Downloads each song from Navidrome temporarily to analyze BPM, key, energy…" />
        <div className="grid gap-4 md:grid-cols-3">
          <div>
            <label className="label" htmlFor="audio_transcode">
              Transcode for analysis
            </label>
            <select id="audio_transcode" className="input" value={s.audio_transcode} onChange={(e) => set("audio_transcode", e.target.value)}>
              <option value="auto">Auto: only formats the analyzer can't read (Opus, Ogg, WMA…)</option>
              <option value="always">Always transcode</option>
              <option value="never">Never (original files only)</option>
            </select>
            <p className="mt-1 text-xs muted">Navidrome does the transcoding, so it needs a matching transcoding configured (it has MP3 by default).</p>
          </div>
          <div>
            <label className="label" htmlFor="audio_transcode_format">
              Transcode format
            </label>
            <select id="audio_transcode_format" className="input" value={s.audio_transcode_format} onChange={(e) => set("audio_transcode_format", e.target.value)}>
              <option value="mp3">MP3</option>
              <option value="flac">FLAC</option>
              <option value="aac">AAC</option>
            </select>
          </div>
          <Field k="audio_transcode_bitrate" label="Transcode bitrate (kbps)" s={s} set={set} type="number" hint="Max bitrate requested from Navidrome" />
        </div>
      </section>

      <section className="card space-y-4">
        <h2 className="text-lg font-bold">Playlists</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <Field k="max_per_artist" label="Max tracks per artist" s={s} set={set} type="number" />
          <Field k="edit_max_add" label="Edit: max songs added" s={s} set={set} type="number" />
          <Field k="learned_warning_pct" label="Warn below learned %" s={s} set={set} type="number" />
          <Field k="transition_max_bpm_delta" label="Flow: max BPM jump" s={s} set={set} type="number" />
          <Field k="transition_max_camelot" label="Flow: max Camelot steps" s={s} set={set} type="number" />
          <Field k="transition_max_energy_delta" label="Flow: max energy jump" s={s} set={set} type="number" step={0.05} />
          <Field k="flow_retries" label="Flow: reorder retries" s={s} set={set} type="number" />
        </div>
      </section>

      <section className="card space-y-4">
        <h2 className="text-lg font-bold">Cover art</h2>
        <div>
          <label className="label" htmlFor="cover_mode">
            Mode
          </label>
          <select id="cover_mode" className="input max-w-md" value={s.cover_mode} onChange={(e) => set("cover_mode", e.target.value)}>
            <option value="svg">SVG via text LLM (default)</option>
            <option value="image">Image model (OpenAI-compatible images endpoint)</option>
          </select>
        </div>
        {s.cover_mode === "image" && (
          <div className="grid gap-4 md:grid-cols-3">
            <Field k="image_base_url" label="Images base URL" s={s} set={set} hint="Blank = main LLM URL" />
            <Field k="image_api_key" label="Images API key" s={s} set={set} type="password" hint="Blank = main LLM key" />
            <Field k="image_model" label="Image model" s={s} set={set} />
          </div>
        )}
        <p className="text-xs muted">If image generation fails, Harmonic falls back to SVG, then to a locally drawn gradient cover.</p>
      </section>
    </form>
  );
}
