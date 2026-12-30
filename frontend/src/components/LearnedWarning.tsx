import { Link } from "react-router-dom";
import { useLibStatus } from "./useFacets";

export function LearnedWarning() {
  const s = useLibStatus();
  if (!s || s.learned_pct >= (s.learned_warning_pct ?? 30)) return null;
  return (
    <div role="alert" className="mb-6 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-800 dark:text-amber-200">
      <strong>Your DJ only knows {Math.floor(s.learned_pct)}% of your library</strong> ({s.counts.learned} of {s.counts.total} songs). Only learned songs can be used in
      playlists, so results may be limited.{" "}
      <Link to="/library" className="font-semibold underline">
        Go to Library to learn more songs →
      </Link>
    </div>
  );
}
