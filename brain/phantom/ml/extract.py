"""Demo discovery, validation and extraction (demoparser2 -> parquet cache).

Field names below were verified against demoparser2 0.42.2 on real CS2
demos (see docs/RESEARCH.md).  Notes:
* pro GOTV demos often lack round_start/round_end/footstep events; rounds are
  derived from ``total_rounds_played`` + ``is_freeze_period``;
* demoparser2 velocity columns are NaN for sparse ticks, so velocity is
  recomputed here from positions;
* every row is keyed by ``demo_id`` (sha1 of the file head + size) so the
  train/validation split can be done per MATCH (no leakage).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger("phantom.ml.extract")

MAGIC = b"PBDEMS2\x00"
TICK_PROPS = [
    "X", "Y", "Z", "pitch", "yaw", "health", "armor_value", "is_alive", "team_num",
    "active_weapon_name", "last_place_name", "FIRE", "DUCK", "JUMP", "balance",
    "is_freeze_period", "is_warmup_period", "total_rounds_played", "game_time",
    "is_bomb_planted", "flash_duration", "is_scoped", "has_defuser",
]
EVENTS = ["player_death", "weapon_fire", "player_hurt", "bomb_planted", "round_freeze_end"]


@dataclass
class DemoInfo:
    path: str
    demo_id: str
    size: int
    map_name: str = ""
    patch_version: str = ""
    server_name: str = ""
    valid: bool = False
    error: str = ""


def demo_id(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
    h.update(str(path.stat().st_size).encode())
    return h.hexdigest()[:16]


def discover(root: Path) -> list[Path]:
    root = Path(root)
    return sorted(p for p in root.rglob("*.dem") if p.is_file())


def validate(path: Path) -> DemoInfo:
    info = DemoInfo(str(path), demo_id(path), path.stat().st_size)
    try:
        with open(path, "rb") as f:
            head = f.read(8)
        if head != MAGIC:
            info.error = "not a CS2 (Source 2) demo: bad magic " + repr(head)
            return info
        from demoparser2 import DemoParser

        hdr = DemoParser(str(path)).parse_header()
        info.map_name = hdr.get("map_name", "")
        info.patch_version = str(hdr.get("patch_version", ""))
        info.server_name = hdr.get("server_name", "")
        if not info.map_name:
            info.error = "header has no map_name"
            return info
        info.valid = True
    except Exception as e:  # corrupted / truncated demos
        info.error = f"{type(e).__name__}: {e}"
    return info


def extract(path: Path, cache_root: Path, stride: int = 4, force: bool = False) -> Path:
    """Parse one demo into ``cache_root/<demo_id>/{ticks,events_*}.parquet``.

    ``stride`` = keep every Nth tick (4 -> 16 Hz).  Returns the cache dir.
    """
    from demoparser2 import DemoParser

    did = demo_id(path)
    out = Path(cache_root) / did
    done = out / "meta.json"
    if done.exists() and not force:
        return out
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    dp = DemoParser(str(path))
    hdr = dp.parse_header()
    # full-rate parse is needed for continuity; then subsample per stride
    ticks = dp.parse_ticks(TICK_PROPS)
    ticks = ticks[ticks["tick"] % stride == 0].copy()
    ticks["demo_id"] = did
    ticks["steamid"] = ticks["steamid"].astype("uint64").astype(str)
    ticks = ticks.sort_values(["steamid", "tick"])
    # recompute velocity from positions (units / s)
    dt = ticks.groupby("steamid")["tick"].diff() / 64.0
    for ax in ("X", "Y", "Z"):
        ticks[f"v{ax.lower()}"] = ticks.groupby("steamid")[ax].diff() / dt
    ticks.to_parquet(out / "ticks.parquet", index=False)
    available = set(dp.list_game_events())
    ev_counts = {}
    for ev in EVENTS:
        if ev not in available:
            continue
        df = dp.parse_event(ev, player=["X", "Y", "Z", "pitch", "yaw", "last_place_name", "team_num"],
                            other=["total_rounds_played", "is_warmup_period"])
        if isinstance(df, pd.DataFrame) and len(df):
            for c in df.columns:
                if c.endswith("steamid"):
                    df[c] = df[c].astype(str)
            df["demo_id"] = did
            df.to_parquet(out / f"events_{ev}.parquet", index=False)
            ev_counts[ev] = int(len(df))
    meta = {
        "demo_id": did, "file": Path(path).name, "map": hdr.get("map_name", ""),
        "patch_version": str(hdr.get("patch_version", "")), "stride": stride,
        "rows": int(len(ticks)), "events": ev_counts, "parse_seconds": round(time.time() - t0, 1),
        "players": sorted(set(zip(ticks["steamid"], ticks["name"])), key=lambda x: x[1]),
    }
    done.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("extracted %s: %d rows in %.1fs", Path(path).name, len(ticks), time.time() - t0)
    return out


def clean(ticks: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Remove rows that would teach wrong behaviour.  Returns (df, report)."""
    rep = {"input_rows": int(len(ticks))}
    df = ticks
    m = (df["is_warmup_period"] == False) & (df["is_freeze_period"] == False)  # noqa: E712
    rep["dropped_warmup_freeze"] = int((~m).sum())
    df = df[m]
    m = df["is_alive"] == True  # noqa: E712
    rep["dropped_dead"] = int((~m).sum())
    df = df[m]
    m = df["team_num"].isin([2, 3])
    rep["dropped_spectators"] = int((~m).sum())
    df = df[m]
    m = df[["X", "Y", "Z", "pitch", "yaw"]].notna().all(axis=1)
    rep["dropped_nan"] = int((~m).sum())
    df = df[m]
    speed = np.hypot(df["vx"].fillna(0), df["vy"].fillna(0))
    m = speed < 600  # teleports / respawns / round resets
    rep["dropped_teleport"] = int((~m).sum())
    df = df[m].copy()
    df["speed"] = np.hypot(df["vx"].fillna(0), df["vy"].fillna(0))
    # rounds with fewer than 8 distinct players are usually broken segments
    cnt = df.groupby(["demo_id", "total_rounds_played"])["steamid"].nunique()
    bad = cnt[cnt < 8].index
    if len(bad):
        idx = df.set_index(["demo_id", "total_rounds_played"]).index.isin(bad)
        rep["dropped_short_rounds"] = int(idx.sum())
        df = df[~idx]
    rep["output_rows"] = int(len(df))
    return df, rep


def load_cache(cache_dirs: list[Path]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], list[dict]]:
    ticks, events, metas = [], {}, []
    for d in cache_dirs:
        d = Path(d)
        metas.append(json.loads((d / "meta.json").read_text(encoding="utf-8")))
        ticks.append(pd.read_parquet(d / "ticks.parquet"))
        for f in d.glob("events_*.parquet"):
            events.setdefault(f.stem[7:], []).append(pd.read_parquet(f))
    return (pd.concat(ticks, ignore_index=True) if ticks else pd.DataFrame(),
            {k: pd.concat(v, ignore_index=True) for k, v in events.items()}, metas)


def info_dict(i: DemoInfo) -> dict:
    return asdict(i)
