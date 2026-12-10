"""Rounds from parsed demos for Pro Demo Challenge (reads the parquet cache)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

DISPLAY_TO_INTERNAL = {
    "AK-47": "weapon_ak47", "M4A4": "weapon_m4a1", "M4A1-S": "weapon_m4a1_silencer", "Galil AR": "weapon_galilar",
    "FAMAS": "weapon_famas", "SG 553": "weapon_sg556", "AUG": "weapon_aug", "AWP": "weapon_awp", "SSG 08": "weapon_ssg08",
    "MAC-10": "weapon_mac10", "MP9": "weapon_mp9", "MP7": "weapon_mp7", "MP5-SD": "weapon_mp5sd", "UMP-45": "weapon_ump45",
    "P90": "weapon_p90", "PP-Bizon": "weapon_bizon", "Glock-18": "weapon_glock", "P2000": "weapon_hkp2000",
    "USP-S": "weapon_usp_silencer", "P250": "weapon_p250", "Desert Eagle": "weapon_deagle", "Five-SeveN": "weapon_fiveseven",
    "Tec-9": "weapon_tec9", "CZ75-Auto": "weapon_cz75a", "Dual Berettas": "weapon_elite", "R8 Revolver": "weapon_revolver",
    "Nova": "weapon_nova", "XM1014": "weapon_xm1014", "MAG-7": "weapon_mag7", "Sawed-Off": "weapon_sawedoff",
    "SCAR-20": "weapon_scar20", "G3SG1": "weapon_g3sg1", "M249": "weapon_m249", "Negev": "weapon_negev",
}


def list_rounds(cache_dir: Path) -> list[dict]:
    out = []
    for d in sorted(Path(cache_dir).glob("*/meta.json")):
        meta = json.loads(d.read_text(encoding="utf-8"))
        t = pd.read_parquet(d.parent / "ticks.parquet", columns=["total_rounds_played", "is_freeze_period", "is_warmup_period", "tick"])
        live = t[(t["is_freeze_period"] == False) & (t["is_warmup_period"] == False)]  # noqa: E712
        rounds = sorted(int(r) for r in live["total_rounds_played"].unique())
        out.append({"demo_id": meta["demo_id"], "file": meta["file"], "map": meta["map"], "rounds": rounds,
                    "players": [{"steamid": s, "name": n} for s, n in meta["players"]]})
    return out


def load_round(cache_dir: Path, demo_id: str, rnd: int, route_step_ticks: int = 32) -> dict:
    d = Path(cache_dir) / demo_id
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    t = pd.read_parquet(d / "ticks.parquet")
    r = t[(t["total_rounds_played"] == rnd) & (t["is_warmup_period"] == False) & (t["is_freeze_period"] == False)]  # noqa: E712
    if r.empty:
        raise ValueError(f"round {rnd} not found in demo {demo_id}")
    t0 = int(r["tick"].min())
    t1 = int(r["tick"].max())
    players = []
    for sid, g in r.sort_values("tick").groupby("steamid"):
        g = g[g["is_alive"] == True]  # noqa: E712
        if g.empty or int(g["team_num"].iloc[0]) not in (2, 3):
            continue
        first = g.iloc[0]
        route = []
        for _, row in g[(g["tick"] - t0) % route_step_ticks == 0].iterrows():
            route.append([round((int(row["tick"]) - t0) / 64.0, 3), [float(row["X"]), float(row["Y"]), float(row["Z"])]])
        w = DISPLAY_TO_INTERNAL.get(str(first["active_weapon_name"]), "")
        players.append({
            "steamid": str(sid), "name": str(first["name"]), "team": int(first["team_num"]),
            "start": [float(first["X"]), float(first["Y"]), float(first["Z"])], "hp": int(first["health"]),
            "weapons_internal": [w] + (["item_assaultsuit"] if int(first["armor_value"]) > 0 else []) if w else [],
            "route": route, "end_place": str(g["last_place_name"].iloc[-1] or ""),
        })
    return {"map": meta["map"], "demo_id": demo_id, "round": rnd, "duration": (t1 - t0) / 64.0, "players": players,
            "source": meta["file"]}
