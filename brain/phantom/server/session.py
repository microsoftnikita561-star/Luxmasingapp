"""Session controller: runs a training mode on the live server.

Pipeline per snapshot:
  roster (map spec roles -> real bot slots) -> attempt setup actions ->
  BrainRuntime decisions -> outcome detection -> stats + adaptive difficulty
  -> quick restart.

User reaction measurement ("time to first shot", same definition as the
demo feature): first snapshot in which a bot becomes visible from the user's
eye (engine trace mask) -> user's first weapon_fire.  Only counted when the
bot was not visible in the previous 1 s (a genuine appearance).
"""
from __future__ import annotations

import logging
import random
import time
import uuid
from dataclasses import dataclass, field

from ..core.types import Team, WorldState
from ..difficulty.adaptive import AdaptiveState, recommend
from ..difficulty.levels import ADAPTIVE, LEVELS, Level
from ..modes.base import AttemptSpec, ModeContext
from ..modes.catalog import Mode, build_modes
from ..profiles.profile import ProfileStore
from ..stats.db import StatsDB
from .runtime import BotSpec, BrainRuntime

log = logging.getLogger("phantom.session")


@dataclass
class AttemptState:
    spec: AttemptSpec
    roles: dict[str, int] = field(default_factory=dict)
    started: float = 0.0  # wall clock
    started_game: float = 0.0  # game time
    round_no: int = -1
    phase: str = "setup"  # setup|placing|live|done
    kills: int = 0
    deaths: int = 0
    damage: int = 0
    result: str = ""
    rebalanced: bool = False
    ttfs: list[float] = field(default_factory=list)
    _vis_since: dict[int, float] = field(default_factory=dict)
    _last_vis: dict[int, float] = field(default_factory=dict)
    _pending_rt: dict[int, float] = field(default_factory=dict)


class SessionController:
    def __init__(self, runtime_factory, db: StatsDB, profiles: ProfileStore, maps, scenarios_dir, cache_dir, send):
        self.runtime_factory = runtime_factory
        self.db = db
        self.profiles = profiles
        self.maps = maps
        self.cache_dir = cache_dir
        self.send = send  # callable(dict) -> plugin
        self.modes: dict[str, Mode] = build_modes(scenarios_dir, lambda: recommend(self.db))
        self.mode: Mode | None = None
        self.settings: dict = {}
        self.map_name = ""
        self.difficulty = "faceit10"
        self.adaptive = AdaptiveState.from_json(db.get_kv("adaptive"))
        self.runtime: BrainRuntime | None = None
        self.session_id: int | None = None
        self.attempt: AttemptState | None = None
        self.rng = random.Random()
        self._schedule: list[tuple[float, str]] = []
        self.status = "idle"
        self.last_error = ""
        self.history: list[dict] = []
        self.user_slot: int | None = None

    # ---------------------------------------------------------------- control
    def level(self) -> Level:
        if self.difficulty == ADAPTIVE:
            return self.adaptive.level()
        return LEVELS[self.difficulty]

    def start(self, mode_id: str, map_name: str, difficulty: str, settings: dict) -> dict:
        if mode_id not in self.modes:
            raise ValueError(f"unknown mode {mode_id}")
        if difficulty != ADAPTIVE and difficulty not in LEVELS:
            raise ValueError(f"unknown difficulty {difficulty}")
        mk = self.maps.knowledge(map_name)
        if mk is None:
            raise ValueError(f"no map data for {map_name}; import it first")
        self.stop()
        self.mode = self.modes[mode_id]
        self.settings = dict(settings)
        self.settings.setdefault("cache_dir", str(self.cache_dir))
        self.map_name = map_name
        self.difficulty = difficulty
        self.runtime = self.runtime_factory(mk)
        self.session_id = self.db.start_session(mode_id, map_name, difficulty, self.settings)
        self.status = "starting"
        self.last_error = ""
        self._new_attempt(first=True)
        return self.state()

    def stop(self) -> None:
        if self.session_id is not None:
            self.db.end_session(self.session_id)
        if self.runtime is not None:
            self.send({"type": "release", "slots": sorted(self.runtime.controlled)})
        self.session_id = None
        self.mode = None
        self.attempt = None
        self.runtime = None
        self._schedule.clear()
        self.status = "idle"

    def skip(self) -> None:
        if self.mode is not None:
            self._new_attempt()

    # ------------------------------------------------------------- attempts
    def _ctx(self) -> ModeContext:
        mk = self.maps.knowledge(self.map_name)
        ids = [p.id for p in self.profiles.list()]
        return ModeContext(mk, self.rng, ids, self.settings)

    def _new_attempt(self, first: bool = False) -> None:
        try:
            spec = self.mode.next_attempt(self._ctx())
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self.status = "error"
            log.exception("attempt generation failed")
            return
        self.attempt = AttemptState(spec)
        self.status = "setup"
        actions = [{"op": "exec", "cmd": c} for c in spec.cvars] if first else []
        need = {Team.T: len(spec.bots(Team.T)), Team.CT: len(spec.bots(Team.CT))}
        if first:
            actions.append({"op": "kick_bots"})
            for team, n in need.items():
                for _ in range(n):
                    actions.append({"op": "add_bot", "team": team.name})
        self._actions(actions)

    def _actions(self, actions: list[dict]) -> None:
        if actions:
            self.send({"type": "scenario", "id": uuid.uuid4().hex[:8], "actions": actions})

    def _map_roles(self, world: WorldState) -> bool:
        a = self.attempt
        humans = [p for p in world.players.values() if not p.is_bot and p.team in (Team.T, Team.CT, Team.SPECTATOR, Team.NONE)]
        if not humans:
            self.status = "waiting_for_player"
            return False
        self.user_slot = humans[0].slot
        bots = {t: sorted(s for s, p in world.players.items() if p.is_bot and p.team == t) for t in (Team.T, Team.CT)}
        roles = {"user": self.user_slot}
        need = {t: len(a.spec.bots(t)) for t in (Team.T, Team.CT)}
        if any(len(bots[t]) < need[t] for t in need):
            # Rebalance once per attempt: move surplus bots across, add the rest.
            if not a.rebalanced:
                a.rebalanced = True
                acts = []
                for t in (Team.T, Team.CT):
                    o = t.enemy
                    short = need[t] - len(bots[t])
                    surplus = [s for s in bots[o]][need[o]:]
                    for s in surplus[:max(0, short)]:
                        acts.append({"op": "team", "slot": s, "team": t.name})
                        acts.append({"op": "respawn", "slot": s})
                        short -= 1
                    for _ in range(max(0, short)):
                        acts.append({"op": "add_bot", "team": t.name})
                self._actions(acts)
            self.status = "waiting_for_bots (" + ", ".join(f"{t.name} {len(bots[t])}/{need[t]}" for t in need) + ")"
            return False
        for team in (Team.T, Team.CT):
            want = a.spec.bots(team)
            for pl, slot in zip(want, bots[team]):
                roles[pl.role] = slot
        a.roles = roles
        # extra bots not needed by this attempt are kicked by count mismatch on next first-setup; leave them uncontrolled
        rt = self.runtime
        lvl = self.level()
        for pl in a.spec.placements:
            if pl.role == "user":
                continue
            slot = roles[pl.role]
            prof = None
            if pl.profile:
                try:
                    prof = self.profiles.get(pl.profile)
                except KeyError:
                    prof = None
            if prof is None:
                prof = self.profiles.list()[0]
            cur = rt.specs.get(slot)
            if cur is None or cur.profile.id != prof.id or cur.level.rating != lvl.rating:
                rt.set_bot(BotSpec(slot, prof, lvl))
        for slot in list(rt.controlled):
            if slot not in roles.values():
                rt.remove_bot(slot)
        return True

    def _place(self, world: WorldState) -> None:
        a = self.attempt
        acts = []
        for pl in a.spec.placements:
            slot = a.roles[pl.role]
            p = world.players.get(slot)
            if a.spec.notes.get("native_spawns"):
                continue
            if p is not None and p.team != pl.team:
                acts.append({"op": "team", "slot": slot, "team": pl.team.name})
            if p is not None and not p.alive:
                acts.append({"op": "respawn", "slot": slot})
        self._actions(acts)
        self._schedule.append((time.time() + 0.35, "teleport"))
        a.phase = "placing"

    def _teleport(self) -> None:
        a = self.attempt
        acts = []
        for pl in a.spec.placements:
            slot = a.roles[pl.role]
            acts.append({"op": "teleport", "slot": slot, "pos": pl.pos.to_list(), "angles": pl.angles()})
            acts.append({"op": "strip", "slot": slot, "keep_knife": True})
            if pl.weapons:
                acts.append({"op": "give", "slot": slot, "items": pl.weapons})
            acts.append({"op": "set_health", "slot": slot, "hp": pl.hp, "armor": pl.armor, "helmet": pl.helmet})
        self._actions(acts)
        directives = {}
        for role, d in a.spec.directives.items():
            if role in a.roles:
                d.slot = a.roles[role]
                directives[d.slot] = d
        self.runtime.use_team_plans = a.spec.team_plans
        self.runtime.begin_attempt(directives)
        a.phase = "live"
        a.started = time.time()
        self.status = "live"
        self._actions([{"op": "msg", "center": True, "text": f"{self.mode.name_ru}: {a.spec.scenario}"}])

    # ---------------------------------------------------------------- loop
    def on_snapshot(self, world: WorldState) -> list[dict]:
        now = time.time()
        due = [s for s in self._schedule if s[0] <= now]
        self._schedule = [s for s in self._schedule if s[0] > now]
        for _, what in due:
            if what == "teleport" and self.attempt is not None:
                self._teleport()
            elif what == "next":
                self._new_attempt()
        a = self.attempt
        if self.mode is None or a is None or self.runtime is None:
            return []
        if a.phase == "setup":
            if not self._map_roles(world):
                return []
            if a.spec.round_based:
                a.phase = "await_round"
                if a.spec.notes.get("native_spawns"):
                    self.runtime.use_team_plans = True
                    a.phase = "live"
                    a.started = now
                    self.status = "live"
                else:
                    self._actions([{"op": "exec", "cmd": "mp_restartgame 1"}])
            else:
                self._place(world)
        if a.phase == "await_round" and world.round.phase in ("freeze", "live") and world.round.number != a.round_no:
            a.round_no = world.round.number
            self._place(world)
        if a.phase != "live":
            return []
        a.started_game = a.started_game or world.time
        self._measure(world, a)
        self._outcome(world, a)
        cmds = self.runtime.step(world)
        return [c.to_json() for c in cmds]

    def _measure(self, world: WorldState, a: AttemptState) -> None:
        u = self.user_slot
        if u is None:
            return
        for ev in world.events:
            if ev.type == "player_death":
                if ev.data.get("attacker") == u and ev.data.get("victim") != u:
                    a.kills += 1
                if ev.data.get("victim") == u:
                    a.deaths += 1
            elif ev.type == "player_hurt" and ev.data.get("attacker") == u:
                a.damage += int(ev.data.get("damage", 0))
            elif ev.type == "weapon_fire" and ev.data.get("slot") == u and a._pending_rt:
                t_first = min(a._pending_rt.values())
                rt = world.time - t_first
                if 0.08 <= rt <= 1.5:
                    a.ttfs.append(rt)
                a._pending_rt.clear()
        for slot in a.roles.values():
            if slot == u:
                continue
            visible = world.visibility.get((u, slot), 0) != 0
            if visible:
                if slot not in a._vis_since and world.time - a._last_vis.get(slot, -1e9) > 1.0:
                    a._pending_rt[slot] = world.time
                a._vis_since.setdefault(slot, world.time)
                a._last_vis[slot] = world.time
            else:
                a._vis_since.pop(slot, None)
                a._pending_rt.pop(slot, None)

    def _outcome(self, world: WorldState, a: AttemptState) -> None:
        if a.result:
            return
        u = world.players.get(self.user_slot) if self.user_slot is not None else None
        enemies = [world.players.get(a.roles[p.role]) for p in a.spec.placements
                   if p.role != "user" and p.team != a.spec.user_team]
        enemies = [e for e in enemies if e is not None]
        result = ""
        if a.spec.round_based:
            for ev in world.events:
                if ev.type == "round_end":
                    w = int(ev.data.get("winner", 0))
                    result = "win" if w == int(a.spec.user_team) else "loss"
        else:
            if u is not None and not u.alive:
                result = "loss"
            elif enemies and all(not e.alive for e in enemies):
                result = "win"
            elif time.time() - a.started > a.spec.time_limit:
                result = "timeout"
        if result:
            self._finish(a, result)

    def on_round_end(self, winner: int) -> None:
        a = self.attempt
        if a is None or a.result or not a.spec.round_based or a.phase != "live":
            return
        self._finish(a, "win" if winner == int(a.spec.user_team) else "loss")

    def _finish(self, a: AttemptState, result: str) -> None:
        a.result = result
        a.phase = "done"
        lvl = self.level()
        profs = sorted({p.profile for p in a.spec.placements if p.profile})
        aid = self.db.add_attempt(
            self.session_id, started=a.started, ended=time.time(), mode=a.spec.mode, map=self.map_name,
            scenario=a.spec.scenario, zone=a.spec.zone, difficulty=lvl.id if self.difficulty != ADAPTIVE else "adaptive",
            difficulty_rating=lvl.rating, profile=",".join(profs), result=result, kills=a.kills, deaths=a.deaths,
            damage=a.damage, details={"notes": a.spec.notes, "ttfs": a.ttfs},
        )
        for v in a.ttfs:
            self.db.add_measurement(aid, "user_ttfs", v, {"mode": a.spec.mode, "zone": a.spec.zone})
        if self.difficulty == ADAPTIVE or self.mode.id == "adaptive":
            self.adaptive.update(result == "win")
            self.db.set_kv("adaptive", self.adaptive.to_json())
            self.db.add_rating(a.spec.mode, self.adaptive.user_rating, self.adaptive.bot_rating)
        self.history.append({"scenario": a.spec.scenario, "result": result, "ttfs": a.ttfs, "t": time.time()})
        self.history = self.history[-50:]
        msg = {"win": "Победа", "loss": "Поражение", "timeout": "Время вышло"}.get(result, result)
        self._actions([{"op": "msg", "center": True, "text": msg}])
        if self.mode is not None and self.mode.id != "full_match":
            self._schedule.append((time.time() + (1.5 if not a.spec.round_based else 4.0), "next"))

    def state(self) -> dict:
        a = self.attempt
        return {
            "status": self.status, "error": self.last_error, "mode": self.mode.id if self.mode else None,
            "map": self.map_name, "difficulty": self.difficulty, "level": vars(self.level()) if self.mode else None,
            "settings": {k: v for k, v in self.settings.items() if k != "cache_dir"},
            "attempt": None if a is None else {
                "scenario": a.spec.scenario, "zone": a.spec.zone, "phase": a.phase, "result": a.result,
                "kills": a.kills, "deaths": a.deaths, "ttfs": a.ttfs, "notes": a.spec.notes,
                "roles": a.roles,
            },
            "adaptive": self.adaptive.to_json(),
            "history": self.history[-10:],
            "runtime": self.runtime.debug_view() if self.runtime else None,
        }
