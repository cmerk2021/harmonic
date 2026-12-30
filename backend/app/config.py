from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    navidrome_url: str = field(default_factory=lambda: os.environ.get("NAVIDROME_URL", "").rstrip("/"))
    app_secret: str = field(default_factory=lambda: os.environ.get("APP_SECRET", ""))
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DATA_DIR", "/data")))
    port: int = field(default_factory=lambda: int(os.environ.get("PORT", "8080")))
    log_level: str = field(default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO").upper())
    llm_base_url: str = field(default_factory=lambda: os.environ.get("LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL", ""))
    static_dir: Path = field(default_factory=lambda: Path(os.environ.get("STATIC_DIR", str(Path(__file__).resolve().parent.parent / "static"))))
    models_dir: Path = field(default_factory=lambda: Path(os.environ.get("MODELS_DIR", "/opt/harmonic/models")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def covers_dir(self) -> Path:
        return self.data_dir / "covers"

    @property
    def art_cache_dir(self) -> Path:
        return self.data_dir / "artcache"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.covers_dir, self.art_cache_dir):
            d.mkdir(parents=True, exist_ok=True)


config = Config()
