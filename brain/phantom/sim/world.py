"""Headless TEST HARNESS for the brain (not a game, not a CS2 replacement).

It runs the exact BrainRuntime code against a simplified world built on a
REAL nav mesh (imported from game data), so the AI pipeline — perception
limits, memory, decisions, humanised aim, team plans, round flow — can be
exercised and measured for hundreds of rounds without a CS2 server.

Simplifications (documented in ARCHITECTURE.md):
* kinematic movement on nav areas with a constant acceleration model;
* LOS: awpy VisibilityChecker on real map triangles when available, else a
  2.5D nav-footprint test (segment must stay above walkable nav);
* hit model: a shot hits if the crosshair-to-body angle is within the body
  part's angular radius plus a speed-dependent spread; fixed damages;
* bomb plant 3.2 s / defuse 10 s (5 s with kit), 40 s fuse.
Numbers from this harness are never reported as in-game results.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..core.geometry import Vec3, angles_to, angular_distance, angular_size, forward
from ..core.types import GameEvent, PlayerState, RoundInfo, Smoke, Team, WorldState, VIS_HEAD, VIS_CHEST, VIS_PELVIS, VIS_FEET
from ..maps.knowledge import MapKnowledge

DT = 1.0 / 32.0
RUN, WALK, CROUCH = 230.0, 120.0, 80.0
ACCEL = 1100.0  # units/s^2 (approximate ground acceleration)


class NavLOS:
    """2.5D line of sight on the nav footprint (fallback)."""

    def __init__(self, mk: MapKnowledge):
        self.mk = mk
        self._cache: dict[tuple, bool] = {}

    def visible(self, a: Vec3, b: Vec3) -> bool:
        key = (int(a.x // 16), int(a.y // 16), int(a.z // 16), int(b.x // 16), int(b.y // 16), int(b.z // 16))
        v = self._cache.get(key)
        if v is None:
            v = self._visible(a, b)
            if len(self._cache) > 400000:
                self._cache.clear()
            self._cache[key] = v
        return v

    def _visible(self, a: Vec3, b: Vec3) -> bool:
        d = a.dist(b)
        n = max(2, int(d / 48.0))
        for i in range(1, n):
            t = i / n
            p = Vec3(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t)
            ar = self.mk.area_at(p, strict=True)
            if ar is None:
                return False
            if p.z < ar.min.z - 8 or p.z > ar.max.z + 140:
                return False
        return True


class AwpyLOS:
    def __init__(self, map_name: str, version: str):
        from awpy import VisibilityChecker

        self.vc = VisibilityChecker(map_name, version=version)

    def visible(self, a: Vec3, b: Vec3) -> bool:
        return bool(self.vc.is_visible((a.x, a.y, a.z), (b.x, b.y, b.z)))


@dataclass
class SimPlayer:
    state: PlayerState
    cooldown: float = 0.0
    plant_t: float = 0.0
    defuse_t: float = 0.0
    last_area: object = None
    step_t: float = 0.0
    kills: int = 0
    shots: int = 0
    hits: int = 0


@dataclass
class RoundResult:
    number: int
    winner: Team
    reason: str
    duration: float
    kills: list[dict] = field(default_factory=list)


class SimWorld:
    def __init__(self, mk: MapKnowledge, los=None, seed: int = 0, round_time: float = 115.0):
        self.mk = mk
        self.los = los or NavLOS(mk)
        self.rng = random.Random(seed)
        self.round_time = round_time
        self.players: dict[int, SimPlayer] = {}
        self.t = 0.0
        self.tick = 0
        self.round_no = 0
        self.round = RoundInfo()
        self.events: list[GameEvent] = []
        self.results: list[RoundResult] = []
        self._round_start_t = 0.0
        self.smokes: list[Smoke] = []
        self.score = {Team.T: 0, Team.CT: 0}

    # ---------------------------------------------------------------- setup
    def spawn_points(self, team: Team) -> list[Vec3]:
        pts = self.mk.spawns_t if team == Team.T else self.mk.spawns_ct
        if pts:
            return list(pts)
        place = "TSpawn" if team == Team.T else "CTSpawn"
        areas = self.mk.areas_in_place(place)
        if not areas:
            raise RuntimeError(f"no spawn data for {team.name} on {self.mk.map_name}")
        return [a.center for a in areas]

    def add_player(self, slot: int, name: str, team: Team, is_bot: bool = True, weapon: str = "weapon_ak47") -> None:
        self.players[slot] = SimPlayer(PlayerState(slot, name, is_bot, team, True, Vec3(), weapon=weapon))

    def start_round(self) -> None:
        self.round_no += 1
        self.events = []
        self.smokes = []
        self._round_start_t = self.t
        spawns = {t: self.spawn_points(t) for t in (Team.T, Team.CT)}
        for t in spawns:
            self.rng.shuffle(spawns[t])
        idx = {Team.T: 0, Team.CT: 0}
        bomber = self.rng.choice([s for s, p in self.players.items() if p.state.team == Team.T])
        for s, p in self.players.items():
            st = p.state
            pts = spawns[st.team]
            pos = pts[idx[st.team] % len(pts)]
            idx[st.team] += 1
            st.pos, st.vel = pos, Vec3()
            st.alive, st.health, st.armor, st.helmet = True, 100, 100, True
            st.weapon = "weapon_ak47" if st.team == Team.T else "weapon_m4a1"
            st.clip, st.reserve = 30, 90
            st.money = 4000
            st.has_bomb = s == bomber
            st.has_defuser = st.team == Team.CT and self.rng.random() < 0.6
            c = self.mk.bombsite_center("A") or Vec3()
            st.pitch, st.yaw = angles_to(pos, c)
            st.pitch = 0.0
            p.cooldown = p.plant_t = p.defuse_t = 0.0
        self.round = RoundInfo(phase="live", time_left=self.round_time, number=self.round_no,
                               score_t=self.score[Team.T], score_ct=self.score[Team.CT], bomb_state="carried")

    # ----------------------------------------------------------- perception
    def _points(self, st: PlayerState) -> list[tuple[int, Vec3]]:
        z = st.pos.z
        h = st.eye_height
        return [(VIS_HEAD, Vec3(st.pos.x, st.pos.y, z + h)), (VIS_CHEST, Vec3(st.pos.x, st.pos.y, z + h * 0.75)),
                (VIS_PELVIS, Vec3(st.pos.x, st.pos.y, z + h * 0.5)), (VIS_FEET, Vec3(st.pos.x, st.pos.y, z + 8))]

    def visibility(self) -> dict[tuple[int, int], int]:
        out = {}
        alive = [p.state for p in self.players.values() if p.state.alive]
        for a in alive:
            for b in alive:
                if a.team == b.team:
                    continue
                if a.pos.dist(b.pos) > 4000:
                    continue
                mask = 0
                for bit, pt in self._points(b):
                    if self.los.visible(a.eye, pt):
                        mask |= bit
                if mask:
                    out[(a.slot, b.slot)] = mask
        return out

    def snapshot(self) -> WorldState:
        self.round.time_left = max(0.0, self.round_time - (self.t - self._round_start_t)) if self.round.bomb_state != "planted" else self.round.time_left
        return WorldState(
            tick=self.tick, time=self.t, map_name=self.mk.map_name, round=self.round,
            players={s: p.state for s, p in self.players.items()},
            visibility=self.visibility(), smokes=list(self.smokes), events=list(self.events),
        )

    # -------------------------------------------------------------- physics
    def apply(self, cmds) -> None:
        self.events = []
        for c in cmds:
            p = self.players.get(c.slot)
            if p is None or not p.state.alive:
                continue
            st = p.state
            if c.pitch is not None:
                st.pitch, st.yaw = c.pitch, c.yaw
            st.ducking = c.crouch or c.move_speed == "crouch"
            st.eye_height = 46.0 if st.ducking else 64.0
            # movement
            vmax = {"run": RUN, "walk": WALK, "crouch": CROUCH, "stop": 0.0}.get(c.move_speed, RUN)
            if st.ducking:
                vmax = min(vmax, CROUCH)
            if c.move_to is not None and vmax > 0:
                d = c.move_to - st.pos
                n = d.length2d()
                want = Vec3(d.x / n * vmax, d.y / n * vmax, 0) if n > 1 else Vec3()
            else:
                want = Vec3()
            dv = want - st.vel
            dvn = dv.length2d()
            step = ACCEL * DT
            if dvn > step:
                dv = dv * (step / dvn)
            st.vel = Vec3(st.vel.x + dv.x, st.vel.y + dv.y, 0)
            newpos = st.pos + st.vel * DT
            ar = self.mk.area_at(newpos, strict=True)
            if ar is None:
                # Nav areas often have small seams (steps, ledges, drops) between
                # connected areas: allow crossing a gap of up to ~40 u towards the
                # current area's neighbours, as a player walking over it would.
                cur = self.mk.area_at(st.pos, strict=True) or p.last_area
                cand = self.mk.area_at(newpos)
                nb = {b for b, _ in self.mk.edges.get(cur.id, ())} if cur is not None else set()
                if cand is not None and (cand is cur or cand.id in nb) and cand.contains2d(newpos, pad=40.0):
                    st.pos = Vec3(newpos.x, newpos.y, st.pos.z)
                else:
                    st.vel = Vec3()
            else:
                newpos = Vec3(newpos.x, newpos.y, ar.center.z if abs(ar.center.z - st.pos.z) < 70 else st.pos.z)
                st.pos = newpos
                p.last_area = ar
            st.place = self.mk.place_of(st.pos)
            sp = st.vel.length2d()
            p.step_t += DT
            if sp > 150 and p.step_t > 0.35:
                p.step_t = 0.0
                self.events.append(GameEvent("footstep", self.tick, {"slot": st.slot, "pos": st.pos.to_list()}))
            # weapons
            p.cooldown = max(0.0, p.cooldown - DT)
            if c.reload and st.reserve > 0 and st.clip < 30:
                take = min(30 - st.clip, st.reserve)
                st.clip += take
                st.reserve -= take
                p.cooldown = 2.4
            if c.fire and c.weapon_slot != "bomb" and p.cooldown <= 0 and st.clip > 0:
                self._shoot(p, sp)
            # objective
            self._objective(p, c)

    def _shoot(self, p: SimPlayer, speed: float) -> None:
        st = p.state
        st.clip -= 1
        p.cooldown = 0.1
        p.shots += 1
        self.events.append(GameEvent("weapon_fire", self.tick, {"slot": st.slot, "weapon": st.weapon, "pos": st.pos.to_list()}))
        spread = 0.25 + 4.0 * max(0.0, speed - 70) / 160.0  # degrees
        best = None
        for q in self.players.values():
            o = q.state
            if not o.alive or o.team == st.team:
                continue
            for bit, pt in self._points(o)[:3]:
                pp, yy = angles_to(st.eye, pt)
                off = angular_distance(st.pitch, st.yaw, pp, yy)
                rad = angular_size(5.5 if bit == VIS_HEAD else 12.0, st.eye.dist(pt)) / 2
                if off <= rad + abs(self.rng.gauss(0, spread)) * 0.5 and self.los.visible(st.eye, pt):
                    if best is None or off < best[0]:
                        best = (off, q, bit)
        if best is None:
            return
        _, q, bit = best
        o = q.state
        dmg = 100 if bit == VIS_HEAD else self.rng.randint(22, 33)
        o.health -= dmg
        p.hits += 1
        self.events.append(GameEvent("player_hurt", self.tick, {"victim": o.slot, "attacker": st.slot, "damage": dmg}))
        if o.health <= 0:
            o.alive = False
            o.vel = Vec3()
            p.kills += 1
            self.events.append(GameEvent("player_death", self.tick, {
                "victim": o.slot, "attacker": st.slot, "victim_name": o.name, "attacker_name": st.name,
                "weapon": st.weapon, "headshot": bit == VIS_HEAD,
                "victim_place": o.place, "attacker_place": st.place}))
            if o.has_bomb:
                o.has_bomb = False
                self.round.bomb_state = "dropped"
                self.round.bomb_pos = o.pos

    def _objective(self, p: SimPlayer, c) -> None:
        st = p.state
        r = self.round
        if st.team == Team.T and st.has_bomb and c.weapon_slot == "bomb" and c.fire:
            site = self.mk.in_bombsite(st.pos)
            if site and st.vel.length2d() < 20:
                p.plant_t += DT
                if p.plant_t >= 3.2:
                    st.has_bomb = False
                    r.bomb_state, r.bomb_pos, r.bomb_site = "planted", st.pos, site
                    r.time_left = 40.0
                    self._plant_t = self.t
                    self.events.append(GameEvent("bomb_planted", self.tick, {"slot": st.slot, "site": site, "pos": st.pos.to_list()}))
            else:
                p.plant_t = 0.0
        if st.team == Team.T and r.bomb_state == "dropped" and r.bomb_pos is not None and st.pos.dist(r.bomb_pos) < 60:
            st.has_bomb = True
            r.bomb_state = "carried"
        if st.team == Team.CT and r.bomb_state == "planted" and c.use and st.pos.dist(r.bomb_pos) < 90:
            p.defuse_t += DT
            if p.defuse_t >= (5.0 if st.has_defuser else 10.0):
                r.bomb_state = "defused"
                self.events.append(GameEvent("bomb_defused", self.tick, {"slot": st.slot}))
        else:
            p.defuse_t = 0.0 if not c.use else p.defuse_t

    # ---------------------------------------------------------------- round
    def advance(self) -> RoundResult | None:
        self.t += DT
        self.tick += 2
        r = self.round
        if r.bomb_state == "planted":
            r.time_left = max(0.0, 40.0 - (self.t - self._plant_t))
            if self.tick % 32 == 0:
                self.events.append(GameEvent("bomb_beep", self.tick, {"pos": r.bomb_pos.to_list()}))
        alive = {t: sum(1 for p in self.players.values() if p.state.alive and p.state.team == t) for t in (Team.T, Team.CT)}
        res = None
        if r.bomb_state == "defused":
            res = (Team.CT, "defused")
        elif r.bomb_state == "planted" and r.time_left <= 0:
            res = (Team.T, "exploded")
        elif alive[Team.T] == 0 and r.bomb_state != "planted":
            res = (Team.CT, "eliminated")
        elif alive[Team.CT] == 0:
            res = (Team.T, "eliminated")
        elif r.bomb_state != "planted" and self.t - self._round_start_t >= self.round_time:
            res = (Team.CT, "time")
        if res is None:
            return None
        self.score[res[0]] += 1
        r.phase = "over"
        rr = RoundResult(self.round_no, res[0], res[1], self.t - self._round_start_t)
        self.results.append(rr)
        return rr
