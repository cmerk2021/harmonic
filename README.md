# Harmonic

**Harmonic** is a self-hosted DJ for your [Navidrome](https://www.navidrome.org/) server. It learns your library
(BPM, key, energy, moods, genres, vibes), then lets an LLM build, extend and edit playlists from *your own songs*
through tool calls, and makes cover art for them.

- **Library**: syncs every song from Navidrome into a local database and "learns" it with Essentia audio analysis, MusicBrainz / Last.fm tags and an LLM tagging pass.
- **Create**: describe a playlist; the DJ searches your library with tools and writes a flow-optimized track list (BPM, Camelot key and energy transitions).
- **Presets**: one-click templates (Discover, eras, your top genres, moods/activities, BPM ranges).
- **Extend**: builds "<Playlist> Extended" with similar, rarely played songs interleaved through the original. The original is never changed.
- **Edit**: tell the DJ what to change in plain English. Additions apply straight away. Removals are **only proposed**, and nothing is removed until you approve it. You can undo the last change.
- **Cover art**: SVG designed by the LLM (sanitized, then rasterized), or an image model, with a local fallback cover.

One container, one port, SQLite. No Redis or Postgres, and no mounted music folder.

> Screenshots
>
> ![Library](docs/screenshots/library.png) <!-- placeholder -->
> ![Create](docs/screenshots/create.png) <!-- placeholder -->
> ![Edit](docs/screenshots/edit.png) <!-- placeholder -->

## Quick start

```bash
cp docker-compose.example.yml docker-compose.yml
# set NAVIDROME_URL, then:
docker compose up -d
```

Open http://localhost:8080 and sign in with your **Navidrome** username and password.

1. Sign in as a Navidrome **admin** (admins can change settings and run sync and learning).
2. **Settings → LLM**: enter an OpenAI-compatible base URL, API key and model, then click **Test connection**. The test also checks tool calling.
3. **Library → Sync now**, then **Learn unlearned songs**. Learning is manual and can be paused or resumed. It continues after a restart.
4. Build playlists in **Create** or **Presets**.

### LLM examples

| Provider | Base URL | Model |
|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini`, `anthropic/claude-3.5-sonnet`, … |
| Ollama | `http://ollama:11434/v1` | `qwen2.5:14b` (needs a tool-capable model) |
| LM Studio | `http://host:1234/v1` | any loaded model with tool support |

You can set an optional cheaper **tagging model** for bulk song tagging. If it is empty, the main model is used.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `NAVIDROME_URL` | — (**required**) | Navidrome base URL, e.g. `http://navidrome:4533`. If it is missing, a setup page is shown. |
| `APP_SECRET` | auto | Signs sessions and encrypts stored credentials and API keys. If unset, one is generated and kept in `/data/secret.key`. |
| `DATA_DIR` | `/data` | SQLite DB (`app.db`), covers, art cache. |
| `PORT` | `8080` | HTTP port. |
| `LOG_LEVEL` | `INFO` | Structured JSON logs. |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | — | Optional defaults. Values saved in Settings take priority. |

## How it works

- **Sync** pages through Subsonic `search3`, upserts the `songs` table and deletes songs that were removed from Navidrome. It runs every N hours (default 6) and from **Sync now**. Sync never starts analysis. Per-user play counts and stars are stored per user.
- **Learning** handles each song in this order:
  1. The audio is streamed from Navidrome's `download` endpoint (falling back to `stream?format=raw`) into a temp file and analyzed with Essentia. This gives RhythmExtractor2013 BPM, KeyExtractor (EDMA) key/scale → Camelot, EBU R128 loudness, danceability and an energy heuristic. Discogs-EffNet models baked into the image add mood (happy/sad/relaxed/aggressive/party), danceability, voice/instrumental and genre scores. The temp file is then deleted.
  2. MusicBrainz tags (rate limited to 1 request/s, with a Harmonic User-Agent) and optional Last.fm tags. Failures here never fail the song.
  3. Batched LLM tagging in JSON mode with lenient parsing and a retry. It produces moods, normalized genres and sub-genres, a vibe sentence, language, valence and instrumentalness.
  Each field records where it came from (`audio` / `api` / `llm` / `tags`).
- **The LLM tool loop** gives the model `get_library_overview`, `search_songs`, `get_similar_songs`, `get_song_details`, `list_artists`, `list_genres`, `list_moods` and `get_user_listening_profile`, plus a submit tool for the current mode. Tool arguments are validated, and errors go back to the model. The number of rounds is capped (default 15). Song IDs are checked on the server: unknown or unlearned IDs are rejected.
- **Flow scoring**: every adjacent pair is scored on BPM change (half-time and double-time count as matches), Camelot distance, energy change, genre overlap and same-artist repeats. Transitions over the thresholds go back to the model to fix (2 retries by default). Any that remain are flagged in the UI.
- **Edit safety**: the LLM has *no* remove tool. `propose_removals` only creates pending records. Tracks are removed only through `POST /api/edit/removals` with the IDs the user approved. Every change re-fetches the playlist first, maps by song ID (never by a stale index), saves a snapshot and checks the result. Undo restores the most recent snapshot.
- **Cover upload** uses Navidrome's native `POST /api/playlist/{id}/image` (Navidrome 0.61+). If it is unsupported, the cover stays in `/data/covers`, is shown in Harmonic, and you get a notice.

## Development

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt        # Essentia is optional locally (audio analysis is skipped without it)
pytest -q
DATA_DIR=./data NAVIDROME_URL=http://localhost:4533 STATIC_DIR=../frontend/dist python -m app.main

# frontend (dev server proxies /api to :8080)
cd frontend && npm install && npm run dev
npm run build
```

Layout: `backend/app` (`routers/`, `services/`, `models.py`, `db.py` with versioned migrations, `data/presets.json`), `backend/tests`, `frontend/src`.

### Adding presets

Edit `backend/app/data/presets.json`. Static cards go in `static`. Era and genre cards are generated from `era_template` / `genre_template` using the decades and top genres in your library.

## Decisions

- **Sync identity**: library sync and audio download use the credentials of the most recently signed-in **admin**. That is why an admin has to sign in once before sync or learning works. Play counts and stars are fetched per user (each user's own Navidrome account) after sync and on first login.
- **Song enumeration**: uses `search3` with an empty query, which Navidrome supports, paged at 500.
- **Removed songs** are hard-deleted from the local DB during sync.
- **Energy** is a heuristic (loudness + onset rate + tempo), blended with aggressive/party model scores when they are available. **Valence** comes from happy vs sad model scores, or an LLM estimate otherwise.
- **Only learned songs** can be *added* by the LLM. Original tracks in Extend can be unlearned, and they are kept as they are.
- **Target length**: either a track count (must match exactly) or a duration goal using real track lengths. "About X" allows ±5%, "Between X and Y" is a hard range, "At least X" allows up to 125% of X, and "No more than X" requires at least 80% of X, so one-sided goals still land near the number you asked for. The DJ has a `measure_playlist` tool to sum durations before it submits. If you give no length, Create defaults to 20 tracks and Extend to adding 10 songs.
- **Discovery slider** is turned into model instructions, plus the `max_plays` / `min_plays` / `starred` search filters, which use the *acting user's* own play data.
- **Edit flow insertion**: when "optimize flow" is on, the DJ picks the songs and the server inserts each one at the position with the best transition cost. The new order is written with `createPlaylist(playlistId=…)` (a full replace), then checked by re-fetching. If the check fails, the snapshot is restored.
- **Duplicates in Edit**: an approved removal removes *every* occurrence of that song from the playlist.
- **Undo** restores the most recent unrestored snapshot (one step per click, and you can click again to go further back).
- **Settings** are admin-only and global. Admin status comes from Navidrome's `adminRole`.
- **History delete** only deletes the local record. It never deletes the Navidrome playlist, and the LLM can't delete anything.
- **Session cookie** is httpOnly, SameSite=Lax and valid for 30 days. It is not marked `Secure` so plain-HTTP LAN setups work. Put it behind HTTPS for remote access.
- **Audio analysis** looks at the middle 4 minutes of each track, to save time.
- **Migrations** use a small versioned migration list (`schema_version` table) instead of Alembic, to keep the container simple.

### Audio formats

Essentia in the image decodes MP3, FLAC, WAV/AIFF, AAC/M4A and Ogg Vorbis. It **cannot decode Opus**. For any format it can't handle (Opus, Ogg, WMA, APE, …), Harmonic asks Navidrome to transcode the song through the Subsonic `stream?format=mp3` endpoint, so your files are never touched. This needs a matching transcoding in Navidrome (**Settings → Transcodings**; MP3 is included by default) and ffmpeg on the Navidrome host (bundled in the official image). You can change this under **Settings → Learning → Transcode for analysis**: *Auto* (default), *Always*, or *Never*.

### Memory and analysis concurrency

Each analysis worker uses about **1.1–1.3 GB of RAM** with the mood/genre models loaded, or about 450 MB without them. Harmonic reads the container's memory limit when learning starts:
- It lowers "Analysis concurrency" if the setting wouldn't fit.
- Below about 1.7 GB, it skips the neural models and still analyzes BPM, key, energy and loudness.
- If a worker is still killed, the songs it was working on are retried once. Repeated crashes stop the job with a clear message and leave the songs *unlearned*, not failed.

## Known limitations

- Audio analysis needs `essentia-tensorflow`, which only ships x86-64 Linux wheels. That's fine here, because the image is amd64-only. Local development on other platforms skips audio analysis.
- MusicBrainz's 1 request/s limit makes tag lookups the slowest step on large libraries. You can turn them off in Settings.
- Playlist cover upload needs a Navidrome version with the native playlist image endpoint.
- LLM quality varies a lot. Small local models may not converge within the tool-round limit. **Test connection** reports when a model doesn't support tool calls.

## License

MIT
