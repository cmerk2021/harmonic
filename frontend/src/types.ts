export interface Song {
  id: string;
  title: string;
  artist: string;
  album: string;
  year?: number | null;
  duration: number;
  play_count?: number;
  starred?: boolean;
  cover_art?: string | null;
  status: string;
  error?: string | null;
  bpm?: number | null;
  key?: string | null;
  scale?: string | null;
  camelot?: string | null;
  energy?: number | null;
  danceability?: number | null;
  valence?: number | null;
  loudness?: number | null;
  instrumentalness?: number | null;
  moods: string[];
  genres: string[];
  subgenres: string[];
  tag_genres: string[];
  api_tags?: string[];
  vibe_text?: string | null;
  decade?: number | null;
  language?: string | null;
  sources?: Record<string, string>;
  learned_at?: string | null;
  [k: string]: any;
}

export interface JobEvent {
  t: string;
  text: string;
  level?: string;
}

export interface Job {
  id: number;
  kind: string;
  status: string;
  progress: Record<string, any>;
  events: JobEvent[];
  result: any;
  error?: string | null;
}

export interface Transition {
  index: number;
  from_id: string;
  to_id: string;
  bpm_delta: number | null;
  camelot_distance: number | null;
  energy_delta: number | null;
  genre_overlap: number;
  same_artist: boolean;
  score: number;
  problems: string[];
}

export interface HistoryItem {
  id: number;
  kind: "create" | "extend" | "edit";
  status: string;
  name: string;
  description: string;
  params: Record<string, any>;
  tracks: string[];
  transitions: Transition[];
  summary: Record<string, any>;
  navidrome_playlist_id?: string | null;
  cover?: string | null;
  cover_uploaded: boolean;
  created_at: string;
  songs?: Record<string, Song>;
  removals?: { id: number; song_id: string; reason: string; status: string }[];
  total_seconds?: number;
}

export interface NdPlaylist {
  id: string;
  name: string;
  songCount: number;
  duration: number;
  owner?: string;
  coverArt?: string;
}
