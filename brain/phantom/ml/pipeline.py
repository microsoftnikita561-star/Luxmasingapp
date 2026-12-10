"""One-command training pipeline.

    python -m phantom.ml.pipeline run            # everything
    python -m phantom.ml.pipeline run --epochs 40 --val-demo <id>
    python -m phantom.ml.pipeline status
    python -m phantom.ml.pipeline fit-profile --player donk

Stages: discover -> validate -> extract -> clean -> features -> map stats
(spawns, place popularity) -> profile fitting (optional) -> dataset ->
baselines -> neural models -> ONNX export + verification -> registry.
If there are no demos, it says so and exits; the server keeps working with
rule-based behaviour.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ..util.config import Config, load_config
from . import extract as ex
from .dataset import Vocab, build_samples, sequences, split_by_match
from .features import basic_features, distribution_summary, fit_ex_gaussian, reaction_times, tempo_features
from .train import Progress, Registry, eval_markov, eval_stay, export_onnx, train_neural, verify_onnx

log = logging.getLogger("phantom.ml")


def _vis_checker(cfg: Config, map_name: str):
    if cfg.awpy_data_dir:
        os.environ["AWPY_DATA_DIR"] = str(cfg.awpy_data_dir)
    try:
        from awpy import VisibilityChecker

        return VisibilityChecker(map_name, version=cfg.awpy_data_version)
    except Exception as e:
        log.warning("no map geometry for %s (%s): reaction-time features skipped. Run `phantom maps download`.", map_name, e)
        return None


def map_stats(raw: pd.DataFrame, clean_df: pd.DataFrame, map_dir: Path, demos: list[str]) -> dict:
    """Real spawns (last freeze-time positions) + place popularity per side."""
    nav_f = map_dir / "nav.json"
    out = {"demos": demos, "place_popularity": {}, "place_popularity_by_phase": {}}
    for side, num in (("T", 2), ("CT", 3)):
        g = clean_df[clean_df["team_num"] == num]
        vc = g["last_place_name"].fillna("").value_counts(normalize=True)
        out["place_popularity"][side] = {k: round(float(v), 4) for k, v in vc.items() if k}
        t0 = g.groupby(["demo_id", "total_rounds_played"])["game_time"].transform("min")
        phase = pd.cut(g["game_time"] - t0, [-1, 20, 45, 75, 1000], labels=["0-20s", "20-45s", "45-75s", "75s+"])
        out["place_popularity_by_phase"][side] = {
            str(ph): {k: round(float(v), 4) for k, v in gg["last_place_name"].fillna("").value_counts(normalize=True).items() if k}
            for ph, gg in g.groupby(phase, observed=True)
        }
    fr = raw[(raw["is_freeze_period"] == True) & (raw["is_warmup_period"] == False) & raw["team_num"].isin([2, 3])]  # noqa: E712
    last = fr.sort_values("tick").groupby(["demo_id", "total_rounds_played", "steamid"]).tail(1)
    spawns = {}
    for side, num in (("T", 2), ("CT", 3)):
        pts = last[last["team_num"] == num][["X", "Y", "Z"]].round(0).drop_duplicates()
        # cluster spawns that differ by < 24 units
        uniq: list[list[float]] = []
        for x, y, z in pts.to_numpy():
            if all(abs(x - u[0]) > 24 or abs(y - u[1]) > 24 for u in uniq):
                uniq.append([float(x), float(y), float(z)])
        spawns[side] = uniq
    out["spawns"] = spawns
    (map_dir / "stats.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    if nav_f.exists() and (spawns["T"] or spawns["CT"]):
        nav = json.loads(nav_f.read_text(encoding="utf-8"))
        nav["spawns_t"] = spawns["T"][:16]
        nav["spawns_ct"] = spawns["CT"][:16]
        nav["spawns_source"] = f"freeze-time positions in {len(demos)} demo(s)"
        nav_f.write_text(json.dumps(nav, separators=(",", ":")), encoding="utf-8")
    return out


def run(cfg: Config, epochs: int = 30, val_demos: list[str] | None = None, kinds=("mlp", "gru"),
        resume: bool = True, seq_len: int = 8) -> dict:
    prog = Progress(cfg.runtime_dir / "training_status.json")
    prog.update(stage="discover", message=f"scanning {cfg.demos_dir}")
    files = ex.discover(cfg.demos_dir)
    if not files:
        prog.update(stage="no_demos", message="no .dem files found — bots keep using rule-based behaviour")
        return {"status": "no_demos"}
    infos = [ex.validate(f) for f in files]
    good = [i for i in infos if i.valid]
    for i in infos:
        if not i.valid:
            prog.update(message=f"rejected {Path(i.path).name}: {i.error}")
    prog.update(stage="extract", demos_total=len(files), demos_valid=len(good),
                message=f"{len(good)}/{len(files)} demos valid")
    by_map: dict[str, list] = {}
    for k, i in enumerate(good):
        prog.update(stage="extract", current=Path(i.path).name, done=k, message=f"extracting {Path(i.path).name}")
        d = ex.extract(Path(i.path), cfg.cache_dir)
        by_map.setdefault(i.map_name, []).append(d)
    report = {"maps": {}, "demos": [ex.info_dict(i) for i in infos], "created": time.time()}
    for map_name, dirs in by_map.items():
        report["maps"][map_name] = _run_map(cfg, map_name, dirs, prog, epochs, val_demos, kinds, resume, seq_len)
    rep_f = cfg.models_dir / "reports" / f"report_{time.strftime('%Y%m%d_%H%M%S')}.json"
    rep_f.parent.mkdir(parents=True, exist_ok=True)
    rep_f.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    prog.update(stage="done", report=str(rep_f), message=f"pipeline finished; report {rep_f.name}")
    return report


def _run_map(cfg, map_name, dirs, prog, epochs, val_demos, kinds, resume, seq_len) -> dict:
    map_dir = cfg.maps_dir / map_name
    out: dict = {"demos": [Path(d).name for d in dirs]}
    raw, events, metas = ex.load_cache(dirs)
    df, crep = ex.clean(raw)
    out["cleaning"] = crep
    prog.update(stage="features", message=f"{map_name}: cleaning {crep}")
    if map_dir.exists():
        stats = map_stats(raw, df, map_dir, [m["demo_id"] for m in metas])
        out["spawns"] = {k: len(v) for k, v in stats["spawns"].items()}
    feats = basic_features(df, events)
    tempo_features(df, feats)
    vc = _vis_checker(cfg, map_name)
    rts, rrep = reaction_times(df, events, map_name, vc)
    out["ttfs_report"] = rrep
    allrt = [x for v in rts.values() for x in v]
    out["ttfs_all"] = distribution_summary(allrt)
    pf_dump = {}
    for sid, pf in feats.items():
        pf.reaction_times = rts.get(sid, [])
        pf_dump[sid] = {"name": pf.name, "demos": pf.demos, "values": pf.values, "samples": pf.samples,
                        "place_share": pf.place_share, "ttfs": distribution_summary(pf.reaction_times),
                        "ttfs_fit": fit_ex_gaussian(pf.reaction_times)}
    feat_f = cfg.data_dir / "features" / f"{map_name}.json"
    feat_f.parent.mkdir(parents=True, exist_ok=True)
    feat_f.write_text(json.dumps(pf_dump, indent=1), encoding="utf-8")
    out["player_features_file"] = str(feat_f)

    # ---- dataset
    nav = map_dir / "nav.json"
    if not nav.exists():
        out["training"] = "skipped: no nav.json for map (run maps import)"
        return out
    v = Vocab.from_nav(nav)
    prog.update(stage="dataset", message=f"{map_name}: building samples")
    samples = build_samples(df, v)
    try:
        tr, va, split = split_by_match(samples, val_demos)
    except ValueError as e:
        out["training"] = f"skipped: {e}"
        prog.update(message=str(e))
        return out
    out["split"] = split
    results = {"stay_same_place": eval_stay(va, len(v.places))}
    markov, results["markov"] = eval_markov(tr, va, len(v.places))
    prog.update(stage="baseline", message=f"{map_name}: baseline markov {results['markov']}")
    version = time.strftime("%Y%m%d_%H%M%S") + "_" + map_name
    vdir = cfg.models_dir / map_name / version
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "markov.json").write_text(json.dumps(markov.to_json()), encoding="utf-8")
    (vdir / "vocab.json").write_text(json.dumps(v.to_json()), encoding="utf-8")
    trained = {}
    try:
        import torch  # noqa: F401

        Xtr_s, ytr, _ = sequences(tr, seq_len)
        Xva_s, yva, _ = sequences(va, seq_len)
        for kind in kinds:
            Xtr = Xtr_s if kind == "gru" else Xtr_s[:, -1, :]
            Xva = Xva_s if kind == "gru" else Xva_s[:, -1, :]
            model, res = train_neural(kind, Xtr, ytr, Xva, yva, len(v.places), cfg.models_dir / map_name / "checkpoints",
                                      prog, epochs=epochs, resume=resume)
            onnx_f = vdir / f"{kind}.onnx"
            export_onnx(model, Xva[:4], onnx_f)
            res["onnx_max_abs_diff"] = verify_onnx(onnx_f, model, Xva[:64])
            results[kind] = res["val"]
            trained[kind] = res
    except ImportError:
        prog.update(message="torch not installed: only the Markov baseline was trained")
    best_kind = min(results, key=lambda k: results[k]["nll"])
    entry = {"version": version, "map": map_name, "created": time.time(), "seq_len": seq_len,
             "split": split, "results": results, "best_kind": best_kind, "best_val": results[best_kind],
             "training": {k: {"history": r["history"], "device": r["device"], "onnx_max_abs_diff": r["onnx_max_abs_diff"]}
                          for k, r in trained.items()},
             "path": str(vdir)}
    (vdir / "meta.json").write_text(json.dumps(entry, indent=1), encoding="utf-8")
    reg = Registry(cfg.models_dir).add(entry)
    out["model_version"] = version
    out["results"] = results
    out["active"] = reg["active"].get(map_name)
    prog.update(stage="trained", message=f"{map_name}: best={best_kind} {results[best_kind]} active={out['active']}")
    return out


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="phantom.ml.pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--epochs", type=int, default=30)
    r.add_argument("--val-demo", action="append", default=None, help="demo_id to hold out (repeatable)")
    r.add_argument("--no-resume", action="store_true")
    r.add_argument("--models", nargs="*", default=["mlp", "gru"])
    sub.add_parser("status")
    sub.add_parser("compare").add_argument("--map", default="de_mirage")
    fp = sub.add_parser("fit-profile")
    fp.add_argument("--player", required=True, help="name as it appears in demos (case-insensitive)")
    fp.add_argument("--map", default=None)
    fp.add_argument("--id", default=None)
    a = ap.parse_args(argv)
    cfg = load_config()
    if a.cmd == "run":
        res = run(cfg, epochs=a.epochs, val_demos=a.val_demo, kinds=tuple(a.models), resume=not a.no_resume)
        print(json.dumps({m: {k: v for k, v in d.items() if k in ("results", "split", "model_version", "active", "training")}
                          for m, d in res.get("maps", {}).items()} or res, indent=1, default=str))
    elif a.cmd == "status":
        f = cfg.runtime_dir / "training_status.json"
        print(f.read_text(encoding="utf-8") if f.exists() else '{"stage": "idle"}')
    elif a.cmd == "compare":
        print(json.dumps(Registry(cfg.models_dir).compare(a.map), indent=1))
    elif a.cmd == "fit-profile":
        from .profile_fit import fit_profile

        p = fit_profile(cfg, a.player, a.map, a.id)
        print(json.dumps(p, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
