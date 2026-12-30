import type { Song } from "../types";
import { TrackRow } from "./TrackList";

/** Before/after diff of a playlist edit. */
export function PlaylistDiff({ before, after, songs }: { before: string[]; after: string[]; songs: Record<string, Song> }) {
  const b = new Set(before);
  const a = new Set(after);
  const removed = before.filter((x) => !a.has(x));
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div>
        <h4 className="mb-2 text-sm font-semibold muted">Before ({before.length})</h4>
        <ol className="space-y-0.5">
          {before.map((id, i) => (
            <li key={`${id}-${i}`}>
              <TrackRow s={songs[id]} index={i} highlight={!a.has(id) ? "remove" : undefined} />
            </li>
          ))}
        </ol>
      </div>
      <div>
        <h4 className="mb-2 text-sm font-semibold muted">
          After ({after.length}) <span className="text-emerald-500">+{after.filter((x) => !b.has(x)).length}</span>{" "}
          {removed.length > 0 && <span className="text-red-500">−{removed.length}</span>}
        </h4>
        <ol className="space-y-0.5">
          {after.map((id, i) => (
            <li key={`${id}-${i}`}>
              <TrackRow s={songs[id]} index={i} highlight={!b.has(id) ? "add" : undefined} />
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
