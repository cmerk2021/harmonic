import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { LearnedWarning } from "../components/LearnedWarning";
import { Empty, ErrorBox, Loading, PageHeader } from "../components/ui";

interface Preset {
  id: string;
  category: string;
  title: string;
  emoji: string;
  subtitle: string;
  params: Record<string, any>;
}

const GRADIENTS = [
  "from-violet-600 to-fuchsia-500",
  "from-sky-600 to-indigo-500",
  "from-emerald-600 to-teal-500",
  "from-orange-500 to-rose-500",
  "from-pink-600 to-purple-600",
  "from-amber-500 to-red-500",
  "from-cyan-600 to-blue-600",
];

export default function PresetsPage() {
  const nav = useNavigate();
  const [presets, setPresets] = useState<Preset[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () =>
    api<{ presets: Preset[] }>("/api/presets")
      .then((r) => setPresets(r.presets))
      .catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);
  if (err) return <ErrorBox error={err} onRetry={load} />;
  if (!presets) return <Loading />;
  const cats = [...new Set(presets.map((p) => p.category))];
  return (
    <div>
      <PageHeader title="Presets" subtitle="One-click templates. Open one in the builder to adjust it, or run it straight away." />
      <LearnedWarning />
      {presets.length === 0 && <Empty title="No presets yet" />}
      <div className="space-y-10">
        {cats.map((c) => (
          <section key={c}>
            <h2 className="mb-4 text-xl font-bold">{c}</h2>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
              {presets
                .filter((p) => p.category === c)
                .map((p, i) => (
                  <article key={p.id} className={`group relative flex aspect-square flex-col justify-between overflow-hidden rounded-2xl bg-gradient-to-br p-4 text-white shadow-lg transition hover:-translate-y-0.5 hover:shadow-xl ${GRADIENTS[(i + c.length) % GRADIENTS.length]}`}>
                    <div className="text-4xl" aria-hidden="true">
                      {p.emoji}
                    </div>
                    <div>
                      <h3 className="text-lg font-extrabold leading-tight">{p.title}</h3>
                      <p className="text-xs text-white/80">{p.subtitle}</p>
                      <div className="mt-3 flex gap-2">
                        <button className="btn bg-white/90 px-3 py-1.5 text-xs text-zinc-900 hover:bg-white" onClick={() => nav("/create", { state: { params: p.params } })}>
                          Customize
                        </button>
                        <button className="btn bg-black/25 px-3 py-1.5 text-xs text-white hover:bg-black/40" onClick={() => nav("/create", { state: { params: p.params, autorun: true } })}>
                          Build now
                        </button>
                      </div>
                    </div>
                  </article>
                ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
