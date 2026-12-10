"""Brain benchmark on the simulation harness (NOT a CS2 measurement).

    python -m phantom.tools.benchmark --rounds 100 [--prior] [--holdout DEMO_ID]

Measures, for 10 bots on a real nav mesh:
* stability: N consecutive rounds without exceptions, all rounds terminate;
* AI latency per update (all 10 bots): p50/p95/p99/max; prior inference;
* process CPU time and RSS;
* outcome mix, round durations, team plans used;
* optional comparison with a HELD-OUT demo (never used for training): place
  occupancy per side (Jensen-Shannon divergence) and share of moving time at
  run / walk speed.  The harness moves bots kinematically, so speed numbers
  reflect the brain's speed *choices*, not CS2 physics.

The report is written to runtime/reports/benchmark_<time>.json.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

from ..core.types import Team
from ..difficulty.levels import LEVELS
from ..maps.knowledge import MapKnowledge
from ..profiles.profile import ProfileStore
from ..server.runtime import BotSpec, BrainRuntime
from ..sim.world import DT, SimWorld
from ..util.config import load_config


def _rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception:
        return None


def jsd(p: dict, q: dict) -> float:
    keys = set(p) | set(q)
    sp, sq = sum(p.values()) or 1.0, sum(q.values()) or 1.0
    out = 0.0
    for k in keys:
        a, b = p.get(k, 0.0) / sp, q.get(k, 0.0) / sq
        m = (a + b) / 2
        if a > 0:
            out += 0.5 * a * math.log2(a / m)
        if b > 0:
            out += 0.5 * b * math.log2(b / m)
    return out


def speed_bins(speeds) -> dict:
    moving = [s for s in speeds if s > 20]
    n = max(1, len(moving))
    return {"moving_share": round(len(moving) / max(1, len(speeds)), 4),
            "walk_share_of_moving": round(sum(1 for s in moving if s <= 150) / n, 4),
            "run_share_of_moving": round(sum(1 for s in moving if s > 150) / n, 4)}


def holdout_stats(cache_dir: Path, demo_id: str) -> dict:
    from ..ml.extract import clean, load_cache

    df, _, metas = load_cache([cache_dir / demo_id])
    df, _ = clean(df)
    out = {"demo_id": demo_id, "rows": int(len(df)), "source": metas[0].get("file", "")[-60:]}
    for team, side in ((2, "T"), (3, "CT")):
        d = df[df["team_num"] == team]
        out[f"places_{side}"] = d["last_place_name"].fillna("").value_counts().to_dict()
        out[f"speed_{side}"] = speed_bins(d["speed"].tolist())
    return out


def run(map_name: str, rounds: int, use_prior: bool, holdout: str | None, seed: int) -> dict:
    cfg = load_config()
    mk = MapKnowledge.load(cfg.maps_dir / map_name / "nav.json")
    prior = None
    if use_prior:
        from ..ml.policy import PolicyPrior, resolve_model_dir

        d = resolve_model_dir(cfg.models_dir, map_name)
        prior = PolicyPrior(d) if d else None
    store = ProfileStore(cfg.profiles_dir)
    profs = store.list()
    w = SimWorld(mk, seed=seed)
    rt = BrainRuntime(mk, seed=seed, policy_prior=prior)
    for i in range(10):
        team = Team.T if i < 5 else Team.CT
        w.add_player(i + 1, f"BOT {i + 1}", team)
        rt.set_bot(BotSpec(i + 1, profs[i % len(profs)], LEVELS["faceit10"]))
    results, durations, plans, errors = collections.Counter(), [], collections.Counter(), []
    places = {"T": collections.Counter(), "CT": collections.Counter()}
    speeds = {"T": [], "CT": []}
    t_wall, cpu0 = time.time(), time.process_time()
    completed = 0
    for r in range(rounds):
        if r and r % 10 == 0:
            print(f"  {r}/{rounds} rounds, {time.time() - t_wall:.0f}s", file=sys.stderr, flush=True)
        w.start_round()
        steps = 0
        try:
            while True:
                ws = w.snapshot()
                cmds = rt.step(ws)
                w.apply(cmds)
                if steps % 8 == 0:
                    for p in ws.players.values():
                        if p.alive:
                            side = "T" if p.team == Team.T else "CT"
                            places[side][p.place] += 1
                            speeds[side].append(p.vel.length2d())
                res = w.advance()
                steps += 1
                if res:
                    results[f"{res.winner.name}:{res.reason}"] += 1
                    durations.append(res.duration)
                    plans[f"T:{rt.team_plans.get('T', {}).get('name')}"] += 1
                    plans[f"CT:{rt.team_plans.get('CT', {}).get('name')}"] += 1
                    completed += 1
                    break
                if steps > int(200 / DT):
                    errors.append(f"round {r + 1}: did not terminate")
                    break
        except Exception as e:
            errors.append(f"round {r + 1}: {type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}")
    wall = time.time() - t_wall
    cpu = time.process_time() - cpu0
    ds = sorted(durations)
    rep = {
        "harness": "phantom.sim (simplified world on real nav mesh; NOT CS2)",
        "map": map_name, "rounds_requested": rounds, "rounds_completed": completed, "errors": errors,
        "with_prior": bool(prior), "prior": prior.perf() if prior else None,
        "brain_latency_per_update_10_bots": rt.stats.summary(),
        "wall_s": round(wall, 1), "cpu_s": round(cpu, 1),
        "simulated_s": round(sum(durations), 1),
        "rss_mb": _rss_mb(),
        "outcomes": dict(results), "plans": dict(plans),
        "round_duration_s": {"p10": round(ds[len(ds) // 10], 1), "median": round(ds[len(ds) // 2], 1),
                             "p90": round(ds[int(len(ds) * 0.9) - 1], 1)} if ds else None,
        "bots": {side: {"speed": speed_bins(speeds[side]),
                        "top_places": dict(places[side].most_common(8))} for side in ("T", "CT")},
    }
    if holdout:
        h = holdout_stats(cfg.cache_dir, holdout)
        rep["holdout_comparison"] = {
            "demo_id": holdout, "note": "held-out demo is not used in training; occupancy JSD 0 = identical, 1 = disjoint",
            **{f"place_jsd_{s}": round(jsd(places[s], h[f"places_{s}"]), 4) for s in ("T", "CT")},
            **{f"humans_speed_{s}": h[f"speed_{s}"] for s in ("T", "CT")},
            **{f"humans_top_places_{s}": dict(sorted(h[f"places_{s}"].items(), key=lambda kv: -kv[1])[:8]) for s in ("T", "CT")},
        }
    return rep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="de_mirage")
    ap.add_argument("--rounds", type=int, default=100)
    ap.add_argument("--prior", action="store_true")
    ap.add_argument("--holdout", default=None, help="demo_id from data/cache to compare against")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    rep = run(a.map, a.rounds, a.prior, a.holdout, a.seed)
    cfg = load_config()
    out = Path(cfg.runtime_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}.json"
    f.write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    print("report:", f)


if __name__ == "__main__":
    main()
