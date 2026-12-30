import { useEffect, useState } from "react";
import { api } from "../api";

export interface Facets {
  genres: [string, number][];
  subgenres: [string, number][];
  moods: [string, number][];
  year_min: number | null;
  year_max: number | null;
  decades: number[];
}

export function useFacets() {
  const [f, setF] = useState<Facets | null>(null);
  useEffect(() => {
    api<Facets>("/api/library/facets").then(setF).catch(() => setF(null));
  }, []);
  return f;
}

export interface LibStatus {
  learned_pct: number;
  learned_warning_pct: number;
  counts: { learned: number; total: number };
}

export function useLibStatus() {
  const [s, setS] = useState<LibStatus | null>(null);
  useEffect(() => {
    api<LibStatus>("/api/library/status").then(setS).catch(() => {});
  }, []);
  return s;
}
