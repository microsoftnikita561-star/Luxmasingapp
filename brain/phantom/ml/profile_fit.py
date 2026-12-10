"""Turn measured player features into a ``demo_derived`` profile.

Only fields with enough samples are overridden; everything else keeps the
neutral default and is listed under ``evidence.not_fitted``.  The mapping
from measurement to parameter is explicit (``MAPPING``) and reported, so it
is always clear which number came from where.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..profiles.profile import Profile, ProfileStore
from ..util.config import Config

# feature -> (profile section, field, transform description, transform, min samples key, min samples)
MAPPING = [
    ("rifle_shots_slow_share", "style", "counter_strafe", "share of rifle shots fired at < 80 u/s", lambda x: x, "rifle_shots", 30),
    ("rifle_shots_crouched_share", "style", "crouch_spray", "share of rifle shots fired crouched", lambda x: x, "rifle_shots", 30),
    ("walk_share", "style", "walk_near_enemy", "share of moving time at walking speed (40-140 u/s)", lambda x: x, "moving", 2000),
    ("place_changes_per_min", "style", "reposition_rate", "place changes per minute / 20, clipped to [0.05,1]",
     lambda x: min(1.0, max(0.05, x / 20.0)), "ticks", 3000),
    ("opening_duel_rate", "style", "aggression", "opening-duel involvement per round / 0.4, clipped to [0,1]",
     lambda x: min(1.0, max(0.0, x / 0.4)), "rounds", 10),
    ("t_site_entry_median_s", "style", "tempo", "1 - (median T site entry time - 15 s) / 60 s, clipped",
     lambda x: min(1.0, max(0.0, 1.0 - (x - 15.0) / 60.0)), "t_site_entries", 5),
    ("awp_shot_share", "style", "awp_preference", "share of shots with sniper rifles", lambda x: x, "shots", 50),
]


def fit_profile(cfg: Config, player: str, map_name: str | None = None, pid: str | None = None) -> dict:
    files = sorted((cfg.data_dir / "features").glob("*.json"))
    if map_name:
        files = [f for f in files if f.stem == map_name]
    if not files:
        raise SystemExit("no extracted features yet: run the pipeline first (train.bat)")
    matches = []
    for f in files:
        for sid, d in json.loads(f.read_text(encoding="utf-8")).items():
            if player.lower() == d["name"].lower() or player.lower() in d["name"].lower():
                matches.append((f.stem, sid, d))
    if not matches:
        raise SystemExit(f"player {player!r} not found in extracted demos")
    # aggregate across maps/demos weighted by samples
    agg_vals: dict[str, list[tuple[float, int]]] = {}
    samples: dict[str, int] = {}
    demos, places, ttfs_fits = set(), {}, []
    for _, sid, d in matches:
        demos.update(d["demos"])
        for k, v in d["values"].items():
            agg_vals.setdefault(k, []).append((v, max(1, d["samples"].get("ticks", 1))))
        for k, v in d["samples"].items():
            samples[k] = samples.get(k, 0) + int(v)
        for side, pl in d["place_share"].items():
            for p, s in pl.items():
                places[f"{side}:{p}"] = places.get(f"{side}:{p}", 0.0) + s
        if d.get("ttfs_fit"):
            ttfs_fits.append(d["ttfs_fit"])
    vals = {k: sum(v * w for v, w in lst) / sum(w for _, w in lst) for k, lst in agg_vals.items()}
    store = ProfileStore(cfg.profiles_dir)
    pid = pid or ("pro_" + player.lower().replace(" ", "_"))
    try:
        prof = store.get(pid)
    except KeyError:
        prof = Profile(id=pid, name=player)
    fitted, not_fitted = {}, []
    for feat, sec, field, desc, fn, skey, smin in MAPPING:
        if feat in vals and samples.get(skey, 0) >= smin:
            val = round(float(fn(vals[feat])), 4)
            setattr(getattr(prof, sec), field, val)
            fitted[f"{sec}.{field}"] = {"value": val, "measurement": feat, "raw": round(vals[feat], 4),
                                        "rule": desc, "samples": samples.get(skey, 0)}
        else:
            not_fitted.append(f"{sec}.{field}")
    tot = sum(places.values()) or 1.0
    prof.style.preferred_places = {k: round(v / tot, 4) for k, v in sorted(places.items(), key=lambda kv: -kv[1])[:30]}
    ttfs = None
    if ttfs_fits:
        n = sum(t["n"] for t in ttfs_fits)
        ttfs = {k: sum(t[k] * t["n"] for t in ttfs_fits) / n for k in ("mu_s", "sigma_s", "tau_s")}
        ttfs["n"] = n
    prof.provenance = "demo_derived"
    prof.reference_player = player
    prof.name = f"{player} (demo-derived)"
    prof.description = (f"Подогнан по {len(demos)} демк(ам): {len(fitted)} параметров измерено, "
                        f"{len(not_fitted)} не хватило данных (см. evidence). Остальное — значения по умолчанию.")
    prof.evidence = {
        "demos": sorted(demos), "maps": sorted({m for m, _, _ in matches}), "fitted": fitted,
        "matched_players": [{"steamid": sid, "name": d["name"], "map": m} for m, sid, d in matches],
        "identity_note": "matched by in-demo player name; verify the steamid belongs to the intended player",
        "not_fitted": not_fitted + ([] if ttfs else ["reaction.*"]),
        "time_to_first_shot_fit": ttfs,
        "note": "time_to_first_shot includes aiming; run `python -m phantom.tools.calibrate` to set reaction.* so that "
                "simulated time-to-first-shot matches this distribution",
    }
    store.save(prof)
    return prof.to_json()
