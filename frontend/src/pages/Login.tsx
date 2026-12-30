import { FormEvent, useState } from "react";
import { api } from "../api";
import type { Me } from "../auth";
import { Logo } from "../components/Logo";
import { Spinner } from "../components/ui";

export default function LoginPage({ onLogin }: { onLogin: (m: Me) => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      onLogin(await api<Me>("/api/auth/login", { body: { username: u, password: p } }));
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid min-h-screen place-items-center bg-[radial-gradient(ellipse_at_top,rgba(139,92,246,.25),transparent_60%)] p-6">
      <form onSubmit={submit} className="card w-full max-w-sm animate-fadein space-y-4 p-8">
        <div className="flex flex-col items-center gap-3 text-center">
          <Logo className="h-14 w-14" />
          <h1 className="bg-gradient-to-r from-brand-400 to-accent-400 bg-clip-text text-3xl font-extrabold text-transparent">Harmonic</h1>
          <p className="text-sm muted">Sign in with your Navidrome account</p>
        </div>
        <div>
          <label className="label" htmlFor="u">
            Username
          </label>
          <input id="u" className="input" autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} required autoFocus />
        </div>
        <div>
          <label className="label" htmlFor="p">
            Password
          </label>
          <input id="p" type="password" className="input" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} required />
        </div>
        {err && (
          <p role="alert" className="text-sm text-red-500">
            {err}
          </p>
        )}
        <button className="btn-primary w-full" disabled={busy}>
          {busy && <Spinner className="h-4 w-4" />} Sign in
        </button>
      </form>
    </div>
  );
}
