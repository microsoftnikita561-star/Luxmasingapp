"""Project configuration (config/phantom.json, overridable by env vars)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


@dataclass
class Config:
    root: Path = ROOT
    demos_dir: Path = ROOT / "demos"
    maps_dir: Path = ROOT / "maps"
    profiles_dir: Path = ROOT / "profiles"
    models_dir: Path = ROOT / "models"
    data_dir: Path = ROOT / "data"
    runtime_dir: Path = ROOT / "runtime"
    logs_dir: Path = ROOT / "logs"
    cache_dir: Path = ROOT / "data" / "cache"
    db_path: Path = ROOT / "data" / "phantom.db"
    awpy_data_dir: Path | None = ROOT / "data" / "awpy"
    awpy_data_version: str = "2000952"
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 27555
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    server_dir: Path = ROOT / "server"
    server_port: int = 27015
    steamcmd_dir: Path = ROOT / "server" / "steamcmd"
    default_map: str = "de_mirage"
    language: str = "ru"
    extra: dict = field(default_factory=dict)


_PATH_KEYS = {"demos_dir", "maps_dir", "profiles_dir", "models_dir", "data_dir", "runtime_dir", "logs_dir",
              "cache_dir", "db_path", "awpy_data_dir", "server_dir", "steamcmd_dir"}


def load_config(path: Path | None = None) -> Config:
    cfg = Config()
    f = Path(path) if path else Path(os.environ.get("PHANTOM_CONFIG", ROOT / "config" / "phantom.json"))
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        for k, v in d.items():
            if k.startswith("_"):
                continue
            if hasattr(cfg, k):
                if k in _PATH_KEYS and v is not None:
                    p = Path(v)
                    v = p if p.is_absolute() else ROOT / p
                setattr(cfg, k, v)
            else:
                cfg.extra[k] = v
    for k in ("demos_dir", "models_dir", "data_dir", "runtime_dir", "awpy_data_dir"):
        env = os.environ.get("PHANTOM_" + k.upper())
        if env:
            setattr(cfg, k, Path(env))
    if os.environ.get("AWPY_DATA_DIR") and not os.environ.get("PHANTOM_AWPY_DATA_DIR"):
        cfg.awpy_data_dir = Path(os.environ["AWPY_DATA_DIR"])
    return cfg
