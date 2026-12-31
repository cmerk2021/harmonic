"""Essentia-based audio analysis. Runs in a worker process (CPU-bound, crash-isolated).

If the essentia package is missing (e.g. local dev), :func:`available` returns False
and learning proceeds with API + LLM enrichment only.
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/opt/harmonic/models"))

# Classification heads on top of discogs-effnet embeddings (if baked into the image).
HEADS = {
    "mood_happy": "mood_happy-discogs-effnet-1",
    "mood_sad": "mood_sad-discogs-effnet-1",
    "mood_relaxed": "mood_relaxed-discogs-effnet-1",
    "mood_aggressive": "mood_aggressive-discogs-effnet-1",
    "mood_party": "mood_party-discogs-effnet-1",
    "danceability": "danceability-discogs-effnet-1",
    "voice_instrumental": "voice_instrumental-discogs-effnet-1",
    "genre": "genre_discogs400-discogs-effnet-1",
}

_cache: dict[str, Any] = {}


def available() -> bool:
    try:
        import essentia  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    if x is None or math.isnan(x):
        return lo
    return max(lo, min(hi, x))


def _models() -> Optional[dict[str, Any]]:
    if "models" in _cache:
        return _cache["models"]
    try:
        import essentia.standard as es
    except Exception:  # noqa: BLE001
        _cache["models"] = None
        return None
    emb_path = MODELS_DIR / "discogs-effnet-bs64-1.pb"
    if not emb_path.exists() or not hasattr(es, "TensorflowPredictEffnetDiscogs"):
        _cache["models"] = None
        return None
    out: dict[str, Any] = {"embed": es.TensorflowPredictEffnetDiscogs(graphFilename=str(emb_path), output="PartitionedCall:1")}
    for name, fname in HEADS.items():
        pb = MODELS_DIR / f"{fname}.pb"
        meta = MODELS_DIR / f"{fname}.json"
        if not pb.exists():
            continue
        try:
            labels = json.loads(meta.read_text()).get("classes", []) if meta.exists() else []
            output = "PartitionedCall:0" if name == "genre" else "model/Softmax"
            out[name] = (es.TensorflowPredict2D(graphFilename=str(pb), input="serving_default_model_Placeholder" if name == "genre" else "model/Placeholder", output=output), labels)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not load model %s: %s", name, exc)
    _cache["models"] = out
    return out


# Formats verified to decode with the Essentia build in the image (tests/e2e). Opus is NOT
# supported and can crash the decoder outright, so it (and anything unknown) is transcoded.
NATIVE_SUFFIXES = {"mp3", "flac", "wav", "wave", "aif", "aiff", "m4a", "mp4", "aac"}


def needs_transcode(suffix: Optional[str], mode: str = "auto") -> bool:
    if mode == "always":
        return True
    if mode == "never":
        return False
    return (suffix or "").lower().lstrip(".") not in NATIVE_SUFFIXES


def sniff_unsupported(path: str) -> Optional[str]:
    """Cheap header check run *before* Essentia, so a bad file fails cleanly instead of crashing a worker."""
    with open(path, "rb") as f:
        head = f.read(4096)
    if not head:
        return "Downloaded file is empty"
    if b"OpusHead" in head:
        return ("File is Opus, which the audio analyzer can't decode. Navidrome did not transcode it: check that "
                "Navidrome has an MP3 transcoding configured (Settings → Transcodings) and ffmpeg available.")
    if head.lstrip()[:1] in (b"{", b"<"):
        return "Server returned an error page instead of audio"
    return None


ANALYSIS_SECONDS = 240  # analyze (at most) the middle 4 minutes


def load_segment(path: str, duration: Optional[float]):  # type: ignore[no-untyped-def]
    """Decode only the middle ANALYSIS_SECONDS of the file at 44.1 kHz mono.

    Decoding the whole file (and decoding it a second time at 16 kHz, as v1.0.x did)
    made memory grow with track length: long tracks/DJ mixes could get the worker
    OOM-killed. EasyLoader with replayGain=-6 is sample-identical to MonoLoader.
    """
    import essentia.standard as es

    if duration and duration > ANALYSIS_SECONDS + 10:
        start = (duration - ANALYSIS_SECONDS) / 2
        audio = es.EasyLoader(filename=path, sampleRate=44100, startTime=start, endTime=start + ANALYSIS_SECONDS, replayGain=-6.0)()
        if audio.size >= 44100 * 2:
            return audio
        # Bad duration metadata: fall through to a full decode.
    audio = es.MonoLoader(filename=path, sampleRate=44100)()
    max_len = 44100 * ANALYSIS_SECONDS
    if audio.size > max_len:
        s0 = (audio.size - max_len) // 2
        audio = audio[s0 : s0 + max_len].copy()
    return audio


def analyze_file(path: str, duration: Optional[float] = None, use_models: bool = True) -> dict[str, Any]:
    """Return audio features. Raises on undecodable audio."""
    import essentia.standard as es
    import numpy as np

    problem = sniff_unsupported(path)
    if problem:
        raise ValueError(problem)
    audio44 = load_segment(path, duration)
    if audio44.size < 44100 * 2:
        raise ValueError("Audio too short or could not be decoded")

    res: dict[str, Any] = {}
    bpm, _beats, conf, _est, _intervals = es.RhythmExtractor2013(method="multifeature")(audio44)
    res["bpm"] = round(float(bpm), 1)
    res["bpm_confidence"] = round(float(conf), 2)
    key, scale, strength = es.KeyExtractor(profileType="edma")(audio44)
    res["key"], res["scale"], res["key_strength"] = key, scale, round(float(strength), 2)
    try:
        dance, _ = es.Danceability()(audio44)
        res["danceability"] = round(_clamp(float(dance) / 3.0), 3)
    except Exception:  # noqa: BLE001
        pass
    try:
        stereo = np.stack([audio44, audio44], axis=1).astype("float32")
        _m, _s, integrated, _lr = es.LoudnessEBUR128(sampleRate=44100)(stereo)
        res["loudness"] = round(float(integrated), 2)
    except Exception:  # noqa: BLE001
        res["loudness"] = round(float(10 * np.log10(np.mean(audio44 ** 2) + 1e-12)), 2)
    # Energy heuristic: loudness + onset density + spectral flux-ish via RMS variance.
    rms = float(np.sqrt(np.mean(audio44 ** 2)))
    try:
        _onsets, onset_rate = es.OnsetRate()(audio44)  # returns (onset times, rate)
    except Exception:  # noqa: BLE001
        onset_rate = 3.0
    loud_n = _clamp((res["loudness"] + 30) / 25)
    onset_n = _clamp(float(onset_rate) / 8.0)
    tempo_n = _clamp((res["bpm"] - 60) / 120)
    res["energy"] = round(_clamp(0.5 * loud_n + 0.3 * onset_n + 0.2 * tempo_n), 3)
    res["rms"] = round(rms, 4)

    models = _models() if use_models else None
    if models:
        # Resample the already-decoded segment instead of decoding the file again.
        audio16 = es.Resample(inputSampleRate=44100, outputSampleRate=16000, quality=4)(audio44)
        emb = models["embed"](audio16)
        cls: dict[str, Any] = {}
        for name, val in models.items():
            if name == "embed":
                continue
            model, labels = val
            preds = model(emb).mean(axis=0)
            if name == "genre":
                top = np.argsort(preds)[::-1][:5]
                cls["genre"] = [[labels[i] if i < len(labels) else str(i), round(float(preds[i]), 3)] for i in top]
            else:
                # binary heads: index of the positive class per metadata
                pos = 0
                if labels:
                    positive = {"happy", "sad", "relaxed", "aggressive", "party", "danceable", "instrumental"}
                    for i, lab in enumerate(labels):
                        if lab.lower() in positive:
                            pos = i
                cls[name] = round(float(preds[pos]), 3)
        res["classifier"] = cls
        if "danceability" in cls:
            res["danceability"] = cls["danceability"]
        if "voice_instrumental" in cls:
            res["instrumentalness"] = cls["voice_instrumental"]
        if "mood_happy" in cls and "mood_sad" in cls:
            res["valence"] = round(_clamp(0.5 + (cls["mood_happy"] - cls["mood_sad"]) / 2), 3)
        if "mood_aggressive" in cls or "mood_party" in cls:
            boost = max(cls.get("mood_aggressive", 0), cls.get("mood_party", 0))
            res["energy"] = round(_clamp(0.6 * res["energy"] + 0.4 * boost + 0.0), 3)
    if "valence" not in res:
        res["valence"] = round(_clamp(0.55 if scale == "major" else 0.4) * 0.7 + 0.3 * (res.get("danceability") or 0.5), 3)
    return res


def classifier_moods(cls: dict[str, Any]) -> list[str]:
    out = []
    for k, label in (("mood_happy", "happy"), ("mood_sad", "sad"), ("mood_relaxed", "relaxed"),
                     ("mood_aggressive", "aggressive"), ("mood_party", "party")):
        if (cls.get(k) or 0) >= 0.6:
            out.append(label)
    return out
