"""Calibrate bot reaction parameters against demo time-to-first-shot (TTFS).

    python -m phantom.tools.calibrate --map de_mirage [--trials 150] [--profile rifler_balanced]

Why: what the demos give us is TTFS = notice + react + turn/flick + decide to
fire, not pure reaction time.  The bot's TTFS emerges from the SAME chain in
the brain (detection model -> ex-Gaussian reaction -> aim submovements ->
fire tolerance), so we tune the reaction parameters until the bot's TTFS
distribution matches the demo distribution, using the demo's own onset
situations (angle between view and enemy, distance) as the test set.

Bot side runs the real BrainRuntime/BotAgent; the world is a minimal
synthetic one (target appears in clear LOS, stands still).  Output:
data/calibration/reaction_<map>.json + the 'calibration' key in the stats DB
(shown in the dashboard).  Nothing is applied to profiles automatically.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import random
import statistics
import time
from pathlib import Path

from ..core.geometry import Vec3
from ..core.types import PlayerState, RoundInfo, Team, VIS_CHEST, VIS_HEAD, VIS_PELVIS, WorldState
from ..difficulty.levels import LEVELS
from ..maps.knowledge import MapKnowledge
from ..profiles.profile import ProfileStore
from ..server.runtime import BotSpec, BrainRuntime
from ..util.config import load_config

QS = (0.1, 0.25, 0.5, 0.75, 0.9)
STEP = 1.0 / 32.0  # snapshot rate of the plugin (every 2 ticks)


def quantiles(x: list[float]) -> list[float]:
    a = sorted(x)
    return [a[min(len(a) - 1, int(q * len(a)))] for q in QS]


def ks(a: list[float], b: list[float]) -> float:
    a, b = sorted(a), sorted(b)
    pts = sorted(set(a) | set(b))
    import bisect

    return max(abs(bisect.bisect_right(a, p) / len(a) - bisect.bisect_right(b, p) / len(b)) for p in pts)


def demo_onsets(cfg, map_name: str) -> tuple[list[dict], dict]:
    from ..ml import extract as ex
    from ..ml.features import reaction_times
    from ..ml.pipeline import _vis_checker

    dirs = [d for d in sorted(Path(cfg.cache_dir).glob("*")) if (d / "meta.json").exists()
            and json.loads((d / "meta.json").read_text(encoding="utf-8")).get("map") == map_name]
    if not dirs:
        raise SystemExit(f"no parsed demos for {map_name} in {cfg.cache_dir}: run train.bat first")
    vc = _vis_checker(cfg, map_name)
    if vc is None:
        raise SystemExit("awpy map geometry missing (install.bat step 'awpy get')")
    raw, events, metas = ex.load_cache(dirs)
    df, _ = ex.clean(raw)
    det: list[dict] = []
    _, rep = reaction_times(df, events, map_name, vc, det)
    rep["demos"] = [m["demo_id"] for m in metas]
    return det, rep


def simulate(mk: MapKnowledge, profile, onsets: list[dict], mu: float, tau: float, sigma: float, seed: int) -> list[float]:
    prof = copy.deepcopy(profile)
    prof.reaction.mu_s, prof.reaction.tau_s, prof.reaction.sigma_s = mu, tau, sigma
    rng = random.Random(seed)
    spot = mk.areas_in_place(mk.places()[0])[0].center
    out = []
    for k, o in enumerate(onsets):
        rt = BrainRuntime(mk, seed=seed + k)
        rt.use_team_plans = False
        rt.set_bot(BotSpec(1, prof, LEVELS["pro"]))
        me = PlayerState(1, "BOT", True, Team.CT, True, spot, health=100, armor=100, weapon="weapon_m4a1_silencer",
                         clip=25, reserve=75, yaw=0.0)
        ang = math.radians(min(o["ecc"], 170.0) * (1 if rng.random() < 0.5 else -1))
        d = max(150.0, o["dist"])
        en = PlayerState(2, "human", False, Team.T, True, Vec3(spot.x + d * math.cos(ang), spot.y + d * math.sin(ang), spot.z),
                         health=100, weapon="weapon_ak47")
        t0, t, fired = 2.0, 0.0, None
        tick = 0
        while t < t0 + 1.6:
            vis = {(1, 2): VIS_HEAD | VIS_CHEST | VIS_PELVIS} if t >= t0 else {}
            # before onset the enemy is elsewhere (not visible, silent)
            w = WorldState(tick=tick, time=t, map_name=mk.map_name, round=RoundInfo(phase="live", time_left=80, number=1),
                           players={1: copy.copy(me), 2: copy.copy(en)}, visibility=vis)
            cmds = rt.step(w)
            c = cmds[0] if cmds else None
            if c is not None and c.pitch is not None:
                me.pitch, me.yaw = c.pitch, c.yaw
            if t >= t0 and c is not None and c.fire:
                fired = t - t0
                break
            t += STEP
            tick += 2
        if fired is not None and 0.08 <= fired <= 1.5:  # same validity window as the demo measurement
            out.append(fired)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="de_mirage")
    ap.add_argument("--trials", type=int, default=150)
    ap.add_argument("--profile", default="rifler_balanced")
    ap.add_argument("--seed", type=int, default=3)
    a = ap.parse_args()
    cfg = load_config()
    mk = MapKnowledge.load(cfg.maps_dir / a.map / "nav.json")
    prof = ProfileStore(cfg.profiles_dir).get(a.profile)
    t_start = time.time()
    det, rep = demo_onsets(cfg, a.map)
    human = [d["ttfs"] for d in det]
    rng = random.Random(a.seed)
    sample = [rng.choice(det) for _ in range(a.trials)]
    base = prof.reaction
    before = simulate(mk, prof, sample, base.mu_s, base.tau_s, base.sigma_s, a.seed)

    best = None
    for mu in (0.10, 0.13, 0.16, 0.19, 0.22, 0.25):
        for tau in (0.03, 0.06, 0.10, 0.15, 0.20):
            sim = simulate(mk, prof, sample, mu, tau, base.sigma_s, a.seed)
            if len(sim) < a.trials * 0.5:
                continue
            loss = sum(abs(x - y) for x, y in zip(quantiles(sim), quantiles(human)))
            if best is None or loss < best[0]:
                best = (loss, mu, tau, sim)
    res = {
        "map": a.map, "profile_used": a.profile, "level_used": "pro", "trials": a.trials,
        "demo_measurement": {**{k: v for k, v in rep.items() if k != "demos"}, "demo_ids": rep["demos"],
                             "n": len(human), "quantiles": dict(zip(map(str, QS), quantiles(human))),
                             "median_onset_ecc_deg": statistics.median(d["ecc"] for d in det)},
        "before": {"reaction": {"mu_s": base.mu_s, "sigma_s": base.sigma_s, "tau_s": base.tau_s}, "n": len(before),
                   "quantiles": dict(zip(map(str, QS), quantiles(before))) if before else None,
                   "ks_vs_demo": round(ks(before, human), 4) if before else None},
        "note": ("TTFS = notice + react + aim + fire decision. Bot TTFS comes from the real brain on a synthetic "
                 "clear-LOS setup with the demo's onset angles/distances; the result is a suggestion, not applied."),
        "elapsed_s": round(time.time() - t_start, 1),
    }
    if best:
        _, mu, tau, sim = best
        res["after"] = {"reaction": {"mu_s": mu, "sigma_s": base.sigma_s, "tau_s": tau}, "n": len(sim),
                        "quantiles": dict(zip(map(str, QS), quantiles(sim))), "ks_vs_demo": round(ks(sim, human), 4)}
    out = Path(cfg.data_dir) / "calibration" / f"reaction_{a.map}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    try:
        from ..stats.db import StatsDB

        StatsDB(cfg.db_path).set_kv("calibration", res)
    except Exception:
        pass
    print(json.dumps(res, indent=1))
    print("saved:", out)


if __name__ == "__main__":
    main()
