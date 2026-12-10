"""Human-like motor/cognitive models and behaviour diversity."""
import collections
import random
import statistics

from phantom.core.types import Team
from phantom.difficulty.levels import LEVELS
from phantom.humanize.aim import AimController, AimParams
from phantom.humanize.state import CognitionParams, CognitiveState, ReactionParams
from phantom.server.runtime import BotSpec, BrainRuntime
from phantom.sim.world import SimWorld


def test_reaction_distribution_human_range():
    cs = CognitiveState(ReactionParams(), CognitionParams(), random.Random(1))
    xs = [cs.sample_reaction(0.0) for _ in range(5000)]
    assert min(xs) >= ReactionParams().min_s  # never superhuman
    med = statistics.median(xs)
    assert 0.18 < med < 0.40
    # right-skewed (ex-Gaussian tail): mean > median
    assert statistics.mean(xs) > med
    # peripheral targets and multiple choices take longer
    per = statistics.median(cs.sample_reaction(40.0) for _ in range(3000))
    hick = statistics.median(cs.sample_reaction(0.0, n_choices=3) for _ in range(3000))
    assert per > med and hick > med


def test_detection_depends_on_eccentricity_and_size():
    cs = CognitiveState(ReactionParams(), CognitionParams(), random.Random(1))
    assert cs.detection_probability(2, 2.0, 0.05) > cs.detection_probability(50, 2.0, 0.05)
    assert cs.detection_probability(10, 2.0, 0.05) > cs.detection_probability(10, 0.1, 0.05)


def _flick(seed, amp=30.0):
    a = AimController(AimParams(), random.Random(seed))
    a.sync(0.0, 0.0)
    a.look_at(0.0, amp)
    traj, t = [], 0.0
    for _ in range(64):
        p, y = a.update(1 / 64)
        t += 1 / 64
        traj.append(y)
    return traj, a


def test_flick_is_smooth_noisy_and_not_perfect():
    finals, firsts = [], []
    for s in range(200):
        traj, a = _flick(s)
        steps = [b - x for x, b in zip(traj, traj[1:])]
        assert max(abs(d) for d in steps) < 15.0  # no instant snap (64 Hz updates)
        firsts.append(traj[3])
        finals.append(traj[-1])
    # endpoint spread exists (signal-dependent noise) but stays near target
    assert statistics.pstdev(firsts) > 0.05
    assert abs(statistics.mean(finals) - 30.0) < 1.5
    assert len({round(f, 3) for f in finals}) > 150  # not identical every time


def test_bigger_flicks_take_longer():
    def settle_time(amp):
        ts = []
        for s in range(60):
            a = AimController(AimParams(), random.Random(s))
            a.sync(0, 0)
            a.look_at(0, amp)
            t = 0.0
            while not a.is_settled() and t < 2:
                a.update(1 / 64)
                t += 1 / 64
            ts.append(t)
        return statistics.median(ts)

    assert settle_time(60) > settle_time(10)  # Fitts' law


def _sim_rounds(mirage, profiles, seed, rounds):
    w = SimWorld(mirage, seed=seed)
    rt = BrainRuntime(mirage, seed=seed)
    ps = profiles.list()
    for i in range(10):
        team = Team.T if i < 5 else Team.CT
        w.add_player(i + 1, f"bot{i + 1}", team)
        rt.set_bot(BotSpec(i + 1, ps[i % len(ps)], LEVELS["faceit10"]))
    plans, results, places = [], [], collections.Counter()
    for _ in range(rounds):
        w.start_round()
        while True:
            ws = w.snapshot()
            cmds = rt.step(ws)
            w.apply(cmds)
            for p in ws.players.values():
                if p.alive:
                    places[p.place] += 1
            r = w.advance()
            if r:
                plans.append((rt.team_plans["T"]["name"], rt.team_plans["CT"]["name"]))
                results.append((r.winner, r.reason))
                break
    return plans, results, places, rt


def test_behaviour_diversity_and_latency(mirage, profiles):
    plans, results, places, rt = _sim_rounds(mirage, profiles, seed=11, rounds=6)
    assert len(set(p[0] for p in plans)) >= 2, plans  # T strategies vary
    assert len(places) >= 10  # bots spread over the map, not one fixed route
    s = rt.stats.summary()
    assert s["p95_ms"] < 15.0, s  # 10 bots per update, CPU
