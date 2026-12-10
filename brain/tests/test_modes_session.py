"""Training modes generate valid attempts; the session controller drives them end to end
through the plugin emulator (bridge protocol messages, JSON round-trip), incl. mode switching."""
import json
import random
from pathlib import Path

import pytest

from conftest import ROOT
from phantom.core.types import Team, WorldState
from phantom.modes.base import ModeContext
from phantom.modes.catalog import CustomScenario, build_modes
from phantom.server import session as session_mod
from phantom.server.runtime import BrainRuntime
from phantom.server.session import SessionController
from phantom.sim import fake_plugin as fp_mod
from phantom.sim.fake_plugin import FakePlugin
from phantom.sim.world import DT
from phantom.stats.db import StatsDB
from phantom.maps.knowledge import MapRegistry

SCEN = ROOT / "scenarios"
GENERIC = ["duels", "prefire", "peek", "retake", "clutch", "site_defense", "full_match", "adaptive"]


@pytest.mark.parametrize("mode", GENERIC)
def test_mode_generates_attempts(mirage, profiles, mode):
    modes = build_modes(SCEN, lambda: [])
    m = modes[mode]
    ids = [p.id for p in profiles.list()]
    seen = set()
    for i in range(8):
        ctx = ModeContext(mirage, random.Random(i), ids, {})
        spec = m.next_attempt(ctx)
        users = [p for p in spec.placements if p.role == "user"]
        assert len(users) == 1
        for p in spec.placements:
            assert mirage.area_at(p.pos) is not None, f"{mode}: placement off the nav mesh"
            if p.role != "user":
                assert p.profile is None or p.profile in ids
        seen.add(spec.scenario)
    assert len(seen) > 1 or mode == "full_match", f"{mode} produced no variety: {seen}"


def test_retake_formats(mirage, profiles):
    m = build_modes(SCEN, lambda: [])["retake"]
    ids = [p.id for p in profiles.list()]
    for fmt in ("1v1", "1v2", "1v3", "2v2", "2v3", "3v3", "5v5"):
        spec = m.next_attempt(ModeContext(mirage, random.Random(1), ids, {"format": fmt}))
        n_ct, n_t = (int(x) for x in fmt.split("v"))
        assert sum(p.team == Team.CT for p in spec.placements) == n_ct
        assert sum(p.team == Team.T for p in spec.placements) == n_t
        assert any("weapon_c4" in p.weapons for p in spec.placements if p.team == Team.T)


def test_custom_scenario_example_valid(mirage, profiles):
    for f in SCEN.glob("*.json"):
        if f.name.startswith("_"):
            continue
        CustomScenario.validate(json.loads(f.read_text(encoding="utf-8")))
    m = CustomScenario(SCEN)
    spec = m.next_attempt(ModeContext(mirage, random.Random(0), [p.id for p in profiles.list()],
                                      {"scenario": "mirage_a_hold_vs_palace_ramp.json"}))
    assert len(spec.bots(Team.T)) == 2


def test_custom_scenario_rejects_bad():
    with pytest.raises(ValueError):
        CustomScenario.validate({"map": "de_mirage", "players": [{"role": "bot", "team": "T", "place": "X"}]})


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        return self.t


def drive(mode, settings, steps, monkeypatch, tmp_path, mirage, profiles, ctrl=None, fake=None):
    clock = Clock()
    monkeypatch.setattr(session_mod, "time", clock)
    monkeypatch.setattr(fp_mod, "time", clock)
    fake = fake or FakePlugin(mirage, seed=3)
    sent = []

    def send(m):
        m = json.loads(json.dumps(m))  # wire round-trip
        sent.append(m)
        if m["type"] == "scenario":
            for a in m["actions"]:
                assert fake.op(a) == "", a
        elif m["type"] == "release":
            fake.cmds = {}

    if ctrl is None:
        maps = MapRegistry(ROOT / "maps")
        ctrl = SessionController(lambda mk: BrainRuntime(mk, seed=5), StatsDB(tmp_path / "s.db"), profiles, maps,
                                 SCEN, tmp_path / "cache", send)
    ctrl.start(mode, "de_mirage", "faceit10", settings)
    n_cmd = 0
    for _ in range(steps):
        clock.t += DT
        extra = fake.step()
        if extra and extra["type"] == "round_end":
            ctrl.on_round_end(extra["winner"])
        w = WorldState.from_json(json.loads(json.dumps(fake.snapshot())))
        cmds = ctrl.on_snapshot(w)
        if cmds:
            n_cmd += 1
            from phantom.core.types import BotCommand
            fake.cmds = {c["slot"]: BotCommand.from_json(c) for c in cmds}
    return ctrl, fake, sent, n_cmd


def test_session_duels_end_to_end(monkeypatch, tmp_path, mirage, profiles):
    ctrl, fake, sent, n_cmd = drive("duels", {}, 32 * 120, monkeypatch, tmp_path, mirage, profiles)
    assert n_cmd > 100
    assert len(ctrl.history) >= 3, ctrl.state()
    assert {h["result"] for h in ctrl.history} <= {"win", "loss", "timeout"}
    assert ctrl.db.summary()["attempts"] == len(ctrl.history)
    ops = [a["op"] for m in sent if m["type"] == "scenario" for a in m["actions"]]
    for op in ("kick_bots", "add_bot", "teleport", "give", "set_health"):
        assert op in ops
    # bots are only ever added as bots (no impersonation / renaming ops exist)
    assert not any(op in ("rename", "set_name") for op in ops)


def test_session_round_based_retake(monkeypatch, tmp_path, mirage, profiles):
    ctrl, fake, sent, n_cmd = drive("retake", {"format": "1v2"}, 32 * 150, monkeypatch, tmp_path, mirage, profiles)
    assert len(ctrl.history) >= 1, ctrl.state()
    assert fake.counters["round_end"] >= 1


def test_mode_switch_and_restart(monkeypatch, tmp_path, mirage, profiles):
    ctrl, fake, sent, _ = drive("duels", {}, 32 * 20, monkeypatch, tmp_path, mirage, profiles)
    ctrl2, fake, sent2, n_cmd = drive("prefire", {}, 32 * 20, monkeypatch, tmp_path, mirage, profiles, ctrl=ctrl, fake=fake)
    assert ctrl.mode.id == "prefire" and n_cmd > 50
    ctrl.stop()
    assert ctrl.state()["status"] == "idle"
    ctrl3, fake, _, n_cmd = drive("duels", {}, 32 * 20, monkeypatch, tmp_path, mirage, profiles, ctrl=ctrl, fake=fake)
    assert ctrl.status in ("live", "setup", "placing") and n_cmd > 50
