"""Fair play: bots get no hidden information (see ARCHITECTURE.md, 'Observation layer')."""
import ast
import copy
from pathlib import Path

from conftest import BRAIN, player, world
from phantom.core.types import GameEvent, Smoke, Team, Vec3, VIS_CHEST, VIS_HEAD
from phantom.difficulty.levels import LEVELS
from phantom.perception.observation import ObservationBuilder
from phantom.server.runtime import BotSpec, BrainRuntime

ME = Vec3(0, 0, 0)
FRONT = Vec3(800, 0, 0)  # yaw 0 looks along +x
BEHIND = Vec3(-800, 0, 0)


def obs_for(w, slot=1, seed=1):
    return ObservationBuilder(seed=seed).build(w, slot)


def test_hidden_enemy_not_in_observation():
    me, e = player(1, Team.T, ME), player(2, Team.CT, FRONT)
    o = obs_for(world([me, e], vis={}))  # engine traces say: not visible
    assert o.seen == [] and o.radar == []


def test_visible_enemy_in_fov_is_seen():
    me, e = player(1, Team.T, ME), player(2, Team.CT, FRONT)
    o = obs_for(world([me, e], vis={(1, 2): VIS_HEAD | VIS_CHEST}))
    assert [s.slot for s in o.seen] == [2]


def test_fov_limit():
    me, e = player(1, Team.T, ME), player(2, Team.CT, BEHIND)
    o = obs_for(world([me, e], vis={(1, 2): VIS_HEAD}))
    assert o.seen == []


def test_smoke_blocks_sight():
    me, e = player(1, Team.T, ME), player(2, Team.CT, FRONT)
    o = obs_for(world([me, e], vis={(1, 2): VIS_HEAD}, smokes=[Smoke(Vec3(400, 0, 0), 0.0)]))
    assert o.seen == []


def test_flash_blinds():
    me, e = player(1, Team.T, ME, flash=2.0), player(2, Team.CT, FRONT)
    o = obs_for(world([me, e], vis={(1, 2): VIS_HEAD}))
    assert o.seen == []


def test_radar_only_from_teammates_sight():
    me, mate = player(1, Team.T, ME), player(3, Team.T, Vec3(0, 900, 0), yaw=0.0)
    e = player(2, Team.CT, Vec3(900, 900, 0))
    o = obs_for(world([me, mate, e], vis={}))
    assert o.radar == []
    o = obs_for(world([me, mate, e], vis={(3, 2): VIS_HEAD}))
    assert [r.slot for r in o.radar] == [2]


def test_sound_emitter_identity_hidden_and_noisy():
    me, e = player(1, Team.T, ME), player(2, Team.CT, Vec3(500, 300, 0))
    ev = GameEvent("footstep", 600, {"slot": 2, "pos": [500, 300, 0]})
    o = obs_for(world([me, e], events=[ev]))
    assert len(o.sounds) == 1
    s = o.sounds[0]
    assert s.team_hint is None  # enemy footstep: no identity, no team
    assert not hasattr(s, "slot")
    far = obs_for(world([me, player(2, Team.CT, Vec3(5000, 0, 0))], events=[GameEvent("footstep", 600, {"slot": 2, "pos": [5000, 0, 0]})]))
    assert far.sounds == []  # out of hearing range


def _make_runtime(mirage, profiles, seed=7, plans=True):
    rt = BrainRuntime(mirage, seed=seed)
    rt.use_team_plans = plans
    rt.set_bot(BotSpec(1, profiles.get("rifler_balanced"), LEVELS["faceit10"]))
    return rt


import pytest


def _run(mirage, profiles, hid, me, plans, vis_fn=lambda i: {}):
    rt = _make_runtime(mirage, profiles, plans=plans)
    cmds = []
    for i in range(96):
        w = world([copy.deepcopy(me), copy.deepcopy(hid)], vis=vis_fn(i), t=10 + i / 32, tick=640 + 2 * i)
        cmds.append([c.to_json() for c in rt.step(w)])
    return cmds


@pytest.mark.parametrize("plans", [True, False])
def test_bot_decisions_invariant_to_hidden_enemy(mirage, profiles, plans):
    a = mirage.areas_in_place("TSpawn")[0]
    me = player(1, Team.T, a.center)
    h1 = player(2, Team.CT, mirage.areas_in_place("CTSpawn")[0].center, is_bot=False)
    h2 = copy.deepcopy(h1)
    h2.pos = mirage.areas_in_place("BombsiteB")[0].center
    r1, r2 = _run(mirage, profiles, h1, me, plans), _run(mirage, profiles, h2, me, plans)
    assert r1 == r2
    if plans:
        assert any(c and c[0].get("move_to") for c in r1), "bot should be following its plan"
    # Control: an enemy the bot CAN perceive (heard footsteps) must change behaviour,
    # proving the comparison is sensitive enough to catch a leak.
    steps = lambda i: {}
    r3 = _run_events(mirage, profiles, h1, me, plans)
    assert r3 != r1


def _run_events(mirage, profiles, hid, me, plans):
    rt = _make_runtime(mirage, profiles, plans=plans)
    near = copy.deepcopy(hid)
    near.pos = Vec3(me.pos.x + 400, me.pos.y + 200, me.pos.z)
    cmds = []
    for i in range(96):
        ev = [GameEvent("footstep", 640 + 2 * i, {"slot": 2, "pos": near.pos.to_list()})] if i % 8 == 0 else []
        w = world([copy.deepcopy(me), copy.deepcopy(near)], events=ev, t=10 + i / 32, tick=640 + 2 * i)
        cmds.append([c.to_json() for c in rt.step(w)])
    return cmds


DECISION_PKGS = ["decision", "humanize", "memory"]


def test_decision_code_never_imports_world_state():
    """Decision/motor/memory code must only consume Observation, never WorldState."""
    for pkg in DECISION_PKGS:
        for f in (BRAIN / "phantom" / pkg).glob("*.py"):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    names = {n.name for n in node.names}
                    assert "WorldState" not in names and "PlayerState" not in names, f"{f.name} imports full state"
                if isinstance(node, ast.Name):
                    assert node.id != "WorldState", f"{f.name} references WorldState"


def test_policy_input_has_no_enemy_positions():
    """The learned prior's encoder only reads the bot's own state + public round info."""
    src = (BRAIN / "phantom" / "ml" / "policy.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "state_from_obs")
    attrs = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    assert not attrs & {"seen", "radar", "sounds", "damage"}, attrs
