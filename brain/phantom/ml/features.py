"""Behavioural characteristics extracted from cleaned demo data.

Every number produced here is a *measurement* with a sample count, used to
build ``demo_derived`` profiles and to compare bot behaviour against held-out
human demos (realism metrics).

Reaction time definition (needs map geometry for line of sight):
  engagement = first ``player_hurt`` of attacker A on victim V after >= 3 s
  without damage between them.  t_fire = A's first ``weapon_fire`` within
  1.5 s before the hurt.  t_vis = start of the continuous interval in which
  V was visible from A's eye (awpy VisibilityChecker on real map triangles,
  sampled at the cache stride) that ends at t_fire.  reaction = t_fire - t_vis.
  Engagements where V was already visible at the window start, or with
  reaction < 0.08 s (pre-fire / spam), are counted separately and excluded.
Resolution equals the cache stride (4 ticks = 62.5 ms) — reported alongside.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

log = logging.getLogger("phantom.ml.features")

RIFLES = {"AK-47", "M4A4", "M4A1-S", "Galil AR", "FAMAS", "SG 553", "AUG"}
SNIPERS = {"AWP", "SSG 08", "SCAR-20", "G3SG1"}


@dataclass
class PlayerFeatures:
    steamid: str
    name: str
    demos: list[str] = field(default_factory=list)
    samples: dict[str, int] = field(default_factory=dict)
    values: dict[str, float] = field(default_factory=dict)
    place_share: dict[str, dict[str, float]] = field(default_factory=dict)  # side -> place -> share
    reaction_times: list[float] = field(default_factory=list)


def _side(team_num) -> str:
    return "T" if int(team_num) == 2 else "CT"


def basic_features(ticks: pd.DataFrame, events: dict[str, pd.DataFrame]) -> dict[str, PlayerFeatures]:
    out: dict[str, PlayerFeatures] = {}
    fires = events.get("weapon_fire", pd.DataFrame())
    deaths = events.get("player_death", pd.DataFrame())
    for sid, g in ticks.groupby("steamid"):
        name = g["name"].mode().iloc[0] if len(g) else ""
        pf = PlayerFeatures(sid, str(name), demos=sorted(g["demo_id"].unique().tolist()))
        n = len(g)
        pf.samples["ticks"] = n
        moving = g[g["speed"] > 10]
        pf.values["speed_mean"] = float(moving["speed"].mean()) if len(moving) else 0.0
        # walking-speed share while moving (shift-walk / careful play proxy)
        if len(moving):
            pf.values["walk_share"] = float(((moving["speed"] > 40) & (moving["speed"] < 140)).mean())
            pf.samples["moving"] = len(moving)
        # place changes per minute (reposition / roaming rate)
        changes = 0
        for _, r in g.groupby(["demo_id", "total_rounds_played"]):
            pl = r["last_place_name"].fillna("").to_numpy()
            changes += int((pl[1:] != pl[:-1]).sum())
        minutes = n * 4 / 64.0 / 60.0
        pf.values["place_changes_per_min"] = changes / minutes if minutes > 0 else 0.0
        # time share per place per side
        for side_num, gs in g.groupby("team_num"):
            vc = gs["last_place_name"].fillna("").value_counts(normalize=True)
            pf.place_share[_side(side_num)] = {k: round(float(v), 4) for k, v in vc.items() if k}
        # shooting mechanics from weapon_fire events joined to nearest tick row
        if len(fires) and "user_steamid" in fires.columns:
            fs = fires[fires["user_steamid"] == sid]
            if len(fs):
                gi = g.set_index("tick").sort_index()
                idx = gi.index.searchsorted(fs["tick"].to_numpy()) - 1
                idx = np.clip(idx, 0, len(gi) - 1)
                rows = gi.iloc[idx]
                w = rows["active_weapon_name"].fillna("").to_numpy()
                rif = np.isin(w, list(RIFLES))
                sp = rows["speed"].to_numpy()
                if rif.sum() >= 10:
                    pf.values["rifle_shots_slow_share"] = float((sp[rif] < 80).mean())
                    pf.samples["rifle_shots"] = int(rif.sum())
                    pf.values["rifle_shots_crouched_share"] = float(rows["DUCK"].fillna(False).to_numpy()[rif].mean())
                pf.values["awp_shot_share"] = float(np.isin(w, list(SNIPERS)).mean())
                pf.samples["shots"] = int(len(fs))
        # opening duel involvement (aggression proxy)
        if len(deaths) and "attacker_steamid" in deaths.columns:
            d = deaths.sort_values("tick")
            firsts = d.groupby(["demo_id", "total_rounds_played"]).head(1)
            inv = ((firsts["attacker_steamid"] == sid) | (firsts["user_steamid"] == sid)).sum()
            rounds = g.groupby(["demo_id", "total_rounds_played"]).ngroups
            if rounds:
                pf.values["opening_duel_rate"] = float(inv / rounds)
                pf.samples["rounds"] = int(rounds)
        out[sid] = pf
    return out


def tempo_features(ticks: pd.DataFrame, feats: dict[str, PlayerFeatures]) -> None:
    """Median seconds after freeze end until a T player first enters a bombsite."""
    for sid, g in ticks[ticks["team_num"] == 2].groupby("steamid"):
        times = []
        for _, r in g.groupby(["demo_id", "total_rounds_played"]):
            r = r.sort_values("tick")
            t0 = r["game_time"].iloc[0]
            site = r[r["last_place_name"].isin(["BombsiteA", "BombsiteB"])]
            if len(site):
                times.append(float(site["game_time"].iloc[0] - t0))
        if sid in feats and times:
            feats[sid].values["t_site_entry_median_s"] = float(np.median(times))
            feats[sid].samples["t_site_entries"] = len(times)


def reaction_times(ticks: pd.DataFrame, events: dict[str, pd.DataFrame], map_name: str,
                   vis_checker, details: list | None = None) -> tuple[dict[str, list[float]], dict]:
    """See module docstring.  ``vis_checker`` has ``is_visible(a, b)``.

    If ``details`` is a list, one dict per measured engagement is appended:
    ``{"ttfs", "ecc", "dist"}`` — angle between the shooter's view and the
    victim's chest at visibility onset, and distance (used by calibration)."""
    hurts = events.get("player_hurt", pd.DataFrame())
    fires = events.get("weapon_fire", pd.DataFrame())
    report = {"engagements": 0, "measured": 0, "already_visible": 0, "prefire": 0, "no_fire": 0, "too_slow": 0,
              "resolution_s": 4 / 64.0}
    out: dict[str, list[float]] = {}
    if not len(hurts) or not len(fires) or vis_checker is None:
        return out, report
    hurts = hurts[hurts["attacker_steamid"] != hurts["user_steamid"]].sort_values("tick")
    pos = ticks.set_index(["demo_id", "steamid", "tick"]).sort_index()
    last_pair: dict[tuple, int] = {}
    for _, h in hurts.iterrows():
        a, v, t, did = h["attacker_steamid"], h["user_steamid"], int(h["tick"]), h["demo_id"]
        key = (did, a, v)
        prev = last_pair.get(key)
        last_pair[key] = t
        if prev is not None and t - prev < 3 * 64:
            continue
        report["engagements"] += 1
        fa = fires[(fires["demo_id"] == did) & (fires["user_steamid"] == a) & (fires["tick"] <= t) & (fires["tick"] >= t - 96)]
        if not len(fa):
            report["no_fire"] += 1
            continue
        t_fire = int(fa["tick"].min())
        try:
            pa = pos.loc[(did, a)]
            pv = pos.loc[(did, v)]
        except KeyError:
            continue
        window = [tt for tt in pa.index if t_fire - 3 * 64 <= tt <= t_fire]
        if len(window) < 4:
            continue
        vis_flags = []
        for tt in window:
            if tt not in pv.index:
                vis_flags.append(False)
                continue
            ra, rv = pa.loc[tt], pv.loc[tt]
            eye = (float(ra["X"]), float(ra["Y"]), float(ra["Z"]) + 64.0)
            head = (float(rv["X"]), float(rv["Y"]), float(rv["Z"]) + 60.0)
            chest = (float(rv["X"]), float(rv["Y"]), float(rv["Z"]) + 45.0)
            vis_flags.append(bool(vis_checker.is_visible(eye, head) or vis_checker.is_visible(eye, chest)))
        if not vis_flags[-1]:
            # fired at something not yet visible from the sampled tick: pre-fire / wallbang
            report["prefire"] += 1
            continue
        i = len(vis_flags) - 1
        while i > 0 and vis_flags[i - 1]:
            i -= 1
        if i == 0:
            report["already_visible"] += 1
            continue
        rt = (t_fire - window[i]) / 64.0
        if rt < 0.08:
            report["prefire"] += 1
            continue
        if rt > 1.5:
            report["too_slow"] += 1
            continue
        out.setdefault(a, []).append(rt)
        report["measured"] += 1
        if details is not None:
            ra, rv = pa.loc[window[i]], pv.loc[window[i]]
            dx, dy = float(rv["X"]) - float(ra["X"]), float(rv["Y"]) - float(ra["Y"])
            dz = (float(rv["Z"]) + 45.0) - (float(ra["Z"]) + 64.0)
            yaw_to = math.degrees(math.atan2(dy, dx))
            pitch_to = -math.degrees(math.atan2(dz, math.hypot(dx, dy)))
            dyaw = (yaw_to - float(ra["yaw"]) + 180.0) % 360.0 - 180.0
            dpitch = pitch_to - float(ra["pitch"])
            details.append({"ttfs": rt, "ecc": math.hypot(dyaw, dpitch), "dist": math.hypot(dx, dy)})
    return out, report


def fit_ex_gaussian(x: list[float]) -> dict[str, float] | None:
    """Method-of-moments ex-Gaussian fit (mu, sigma, tau)."""
    if len(x) < 15:
        return None
    a = np.asarray(x, dtype=float)
    m, s = a.mean(), a.std(ddof=1)
    skew = float(((a - m) ** 3).mean() / (s ** 3 + 1e-12))
    skew = min(max(skew, 0.05), 1.9)
    tau = s * (skew / 2.0) ** (1.0 / 3.0)
    sigma = math.sqrt(max(1e-6, s * s - tau * tau))
    mu = m - tau
    return {"mu_s": float(mu), "sigma_s": float(sigma), "tau_s": float(tau), "n": int(len(a))}


def distribution_summary(x) -> dict:
    a = np.asarray(list(x), dtype=float)
    if not len(a):
        return {"n": 0}
    return {"n": int(len(a)), "mean": float(a.mean()), "p10": float(np.percentile(a, 10)),
            "p50": float(np.percentile(a, 50)), "p90": float(np.percentile(a, 90))}
