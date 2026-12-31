"""Fake analyzers run inside real spawned worker processes (must be importable by name)."""
import os
import signal
from pathlib import Path


def analyze(path: str, duration=None, use_models=True):  # noqa: ANN001
    """Behaviour is controlled by a marker file next to the downloaded audio's temp dir."""
    mode = Path(os.environ["HARMONIC_CRASH_MODE_FILE"]).read_text().strip()
    if mode == "error":
        raise ValueError("Audio too short or could not be decoded")
    if mode == "always":
        os.kill(os.getpid(), signal.SIGKILL)  # what the kernel OOM killer does
    if mode.startswith("once:"):
        flag = Path(mode[5:])
        if not flag.exists():
            flag.write_text("x")
            os.kill(os.getpid(), signal.SIGKILL)
    return {"bpm": 120.0, "key": "A", "scale": "minor", "energy": 0.5}
