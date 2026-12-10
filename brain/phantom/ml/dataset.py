"""Dataset for the movement-intent policy ("where will this player be in H s?").

The SAME encoder (``encode``) is used for training rows built from demos and
for live observations at runtime, so features cannot silently diverge.
Inputs contain only information the player legitimately has: own state,
teammates' places (radar), public counts, round clock, bomb state.  Enemy
positions are never inputs.

Split: strictly by match (``demo_id``) — never by round or tick — so that
validation measures generalisation to unseen matches.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

WEAPON_CLASSES = ["rifle", "smg", "pistol", "sniper", "heavy", "other"]
_W = {
    "rifle": {"AK-47", "M4A4", "M4A1-S", "Galil AR", "FAMAS", "SG 553", "AUG"},
    "smg": {"MAC-10", "MP9", "MP7", "MP5-SD", "UMP-45", "P90", "PP-Bizon"},
    "pistol": {"Glock-18", "P2000", "USP-S", "P250", "Desert Eagle", "Five-SeveN", "Tec-9", "CZ75-Auto",
               "Dual Berettas", "R8 Revolver"},
    "sniper": {"AWP", "SSG 08", "SCAR-20", "G3SG1"},
    "heavy": {"Nova", "XM1014", "MAG-7", "Sawed-Off", "M249", "Negev"},
}
_INTERNAL = {  # plugin weapon class names -> display names used by demoparser
    "weapon_ak47": "AK-47", "weapon_m4a1": "M4A4", "weapon_m4a1_silencer": "M4A1-S", "weapon_galilar": "Galil AR",
    "weapon_famas": "FAMAS", "weapon_sg556": "SG 553", "weapon_aug": "AUG", "weapon_awp": "AWP",
    "weapon_ssg08": "SSG 08", "weapon_mac10": "MAC-10", "weapon_mp9": "MP9", "weapon_glock": "Glock-18",
    "weapon_usp_silencer": "USP-S", "weapon_hkp2000": "P2000", "weapon_deagle": "Desert Eagle",
}
ROUND_TIME = 115.0
HORIZON_S = 4.0
SAMPLE_HZ = 2


def weapon_class(name: str) -> str:
    name = _INTERNAL.get(name, name)
    for k, v in _W.items():
        if name in v:
            return k
    return "other"


@dataclass
class Vocab:
    map_name: str
    places: list[str]  # index 0 = unknown
    bounds: tuple[float, float, float, float]  # minx, miny, maxx, maxy

    @staticmethod
    def from_nav(nav_json: Path) -> "Vocab":
        d = json.loads(Path(nav_json).read_text(encoding="utf-8"))
        places = sorted({a["place"] for a in d["areas"] if a["place"]})
        xs = [a["min"][0] for a in d["areas"]] + [a["max"][0] for a in d["areas"]]
        ys = [a["min"][1] for a in d["areas"]] + [a["max"][1] for a in d["areas"]]
        return Vocab(d["map"], [""] + places, (min(xs), min(ys), max(xs), max(ys)))

    def index(self, place: str) -> int:
        try:
            return self.places.index(place)
        except ValueError:
            return 0

    def to_json(self) -> dict:
        return {"map": self.map_name, "places": self.places, "bounds": list(self.bounds)}

    @staticmethod
    def from_json(d: dict) -> "Vocab":
        return Vocab(d["map"], list(d["places"]), tuple(d["bounds"]))

    @property
    def n_features(self) -> int:
        return 13 + len(WEAPON_CLASSES) + 2 * len(self.places)


def encode(v: Vocab, s: dict) -> np.ndarray:
    """s keys: side('T'/'CT'), elapsed, place, mates_places(list), alive_us, alive_them,
    hp, weapon, bomb_planted, x, y, vx, vy, yaw."""
    P = len(v.places)
    f = np.zeros(v.n_features, dtype=np.float32)
    minx, miny, maxx, maxy = v.bounds
    f[0] = 1.0 if s["side"] == "T" else 0.0
    f[1] = min(1.5, s["elapsed"] / ROUND_TIME)
    f[2] = s["alive_us"] / 5.0
    f[3] = s["alive_them"] / 5.0
    f[4] = s["hp"] / 100.0
    f[5] = 1.0 if s["bomb_planted"] else 0.0
    f[6] = (s["x"] - minx) / max(1.0, maxx - minx)
    f[7] = (s["y"] - miny) / max(1.0, maxy - miny)
    f[8] = s["vx"] / 250.0
    f[9] = s["vy"] / 250.0
    f[10] = math.sin(math.radians(s["yaw"]))
    f[11] = math.cos(math.radians(s["yaw"]))
    f[12] = (s["alive_us"] - s["alive_them"]) / 5.0
    f[13 + WEAPON_CLASSES.index(weapon_class(s["weapon"]))] = 1.0
    base = 13 + len(WEAPON_CLASSES)
    f[base + v.index(s["place"])] = 1.0
    mates = s.get("mates_places") or []
    for p in mates:
        f[base + P + v.index(p)] += 1.0 / 4.0
    return f


def build_samples(df: pd.DataFrame, v: Vocab) -> pd.DataFrame:
    """Rows at SAMPLE_HZ with features and the label (place H seconds later)."""
    step = int(64 / SAMPLE_HZ)
    horizon = int(HORIZON_S * 64)
    df = df[df["tick"] % step == 0]
    # round start time = first live tick per round
    t0 = df.groupby(["demo_id", "total_rounds_played"])["game_time"].transform("min")
    df = df.assign(elapsed=df["game_time"] - t0)
    alive = df.groupby(["demo_id", "tick", "team_num"])["steamid"].transform("count")
    df = df.assign(alive_us=alive)
    team_alive = df.groupby(["demo_id", "tick", "team_num"]).size().unstack(fill_value=0)
    places_by_team = df.groupby(["demo_id", "tick", "team_num"])["last_place_name"].apply(list)
    future = df.set_index(["demo_id", "steamid", "tick"])["last_place_name"]
    rows = []
    feats = []
    for r in df.itertuples(index=False):
        key = (r.demo_id, r.steamid, r.tick + horizon)
        if key not in future.index:
            continue
        label = future.loc[key]
        other = 3 if r.team_num == 2 else 2
        try:
            them = int(team_alive.loc[(r.demo_id, r.tick)].get(other, 0))
        except KeyError:
            them = 0
        mates = list(places_by_team.get((r.demo_id, r.tick, r.team_num), []))
        if r.last_place_name in mates:
            mates.remove(r.last_place_name)
        s = {"side": "T" if r.team_num == 2 else "CT", "elapsed": float(r.elapsed), "place": r.last_place_name or "",
             "mates_places": mates, "alive_us": int(r.alive_us), "alive_them": them, "hp": float(r.health),
             "weapon": r.active_weapon_name or "", "bomb_planted": bool(r.is_bomb_planted),
             "x": float(r.X), "y": float(r.Y), "vx": float(0 if pd.isna(r.vx) else r.vx),
             "vy": float(0 if pd.isna(r.vy) else r.vy), "yaw": float(r.yaw)}
        feats.append(encode(v, s))
        rows.append((r.demo_id, r.steamid, int(r.total_rounds_played), int(r.tick), v.index(r.last_place_name or ""),
                     v.index(label or ""), s["side"], s["elapsed"]))
    out = pd.DataFrame(rows, columns=["demo_id", "steamid", "round", "tick", "cur", "label", "side", "elapsed"])
    out["x"] = list(np.stack(feats)) if feats else []
    return out


def split_by_match(samples: pd.DataFrame, val_demos: list[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    demos = sorted(samples["demo_id"].unique())
    if len(demos) < 2:
        raise ValueError("need at least 2 different matches for a leakage-free validation split "
                         f"(found {len(demos)}); put more .dem files into demos/")
    if not val_demos:
        # deterministic: the smallest match by samples goes to validation
        sizes = samples.groupby("demo_id").size().sort_values()
        val_demos = [sizes.index[0]]
    tr = samples[~samples["demo_id"].isin(val_demos)]
    va = samples[samples["demo_id"].isin(val_demos)]
    info = {"train_demos": sorted(tr["demo_id"].unique()), "val_demos": sorted(va["demo_id"].unique()),
            "train_n": int(len(tr)), "val_n": int(len(va))}
    assert not set(info["train_demos"]) & set(info["val_demos"]), "match leakage"
    return tr, va, info


def sequences(samples: pd.DataFrame, seq_len: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Stack the last ``seq_len`` samples of the same player & round (zero-padded)."""
    X, Y, C = [], [], []
    nf = len(samples["x"].iloc[0])
    for _, g in samples.sort_values("tick").groupby(["demo_id", "steamid", "round"]):
        xs = np.stack(g["x"].to_numpy())
        ys = g["label"].to_numpy()
        cs = g["cur"].to_numpy()
        for i in range(len(g)):
            lo = max(0, i - seq_len + 1)
            pad = np.zeros((seq_len - (i - lo + 1), nf), dtype=np.float32)
            X.append(np.concatenate([pad, xs[lo:i + 1]]))
            Y.append(ys[i])
            C.append(cs[i])
    return np.asarray(X, dtype=np.float32), np.asarray(Y), np.asarray(C)
