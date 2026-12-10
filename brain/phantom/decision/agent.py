"""One autonomous bot: perception -> memory -> decision -> humanised action.

Layering (each bot decides on its own; the team plan is only a suggestion):

* **Combat layer** (highest priority, reactive): noticed visible enemy ->
  reaction delay -> ballistic flick + corrective submovements -> fire with
  counter-strafe/burst discipline.  Implemented as a small behaviour tree.
* **Tactical layer** (FSM whose transitions are chosen by Utility AI with
  hysteresis and a human decision delay): follow plan, hold, investigate,
  trade, fall back, rotate, plant, defuse, guard bomb, save, lurk.
* **Motor layer**: path following on the nav graph, speed choice (run / walk
  / crouch), idle micro-movement, and gaze control (check likely angles,
  pre-aim memory, look ahead).

Only ``Observation`` is consumed here (fair-play boundary).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..core.geometry import Vec3, angles_to, angular_size, wrap180
from ..core.types import BotCommand, Observation, Team, VIS_HEAD
from ..difficulty.levels import Level, apply_level
from ..humanize.aim import AimController
from ..humanize.state import CognitiveState
from ..maps.knowledge import MapKnowledge
from ..memory.memory import Memory, TeamComms
from ..profiles.profile import Profile
from .team import Assignment, pick_pos_in_place
from .utility import Option, choose, compose, inverse, linear

SNIPERS = {"weapon_awp", "weapon_ssg08", "weapon_scar20", "weapon_g3sg1"}
PISTOLS = {"weapon_glock", "weapon_hkp2000", "weapon_usp_silencer", "weapon_p250", "weapon_deagle",
           "weapon_fiveseven", "weapon_tec9", "weapon_cz75a", "weapon_elite", "weapon_revolver"}
SMGS = {"weapon_mac10", "weapon_mp9", "weapon_mp7", "weapon_mp5sd", "weapon_ump45", "weapon_p90", "weapon_bizon"}
HEAD_RADIUS = 5.5
BODY_RADIUS = 13.0


@dataclass
class _Pending:
    enemy: int
    ready_at: float


@dataclass
class AgentDebug:
    state: str = ""
    reasons: dict[str, float] = field(default_factory=dict)
    target: str = ""


class BotAgent:
    def __init__(self, slot: int, profile: Profile, level: Level, seed: int,
                 policy_prior=None):
        self.slot = slot
        self.base_profile = profile
        self.level = level
        self.profile = apply_level(profile, level)
        self.rng = random.Random(seed)
        self.cog = CognitiveState(self.profile.reaction, self.profile.cognition, self.rng)
        self.aim = AimController(self.profile.aim, self.rng)
        self.mem = Memory()
        self.prior = policy_prior
        self.state = "follow_plan"
        self.assignment: Assignment | None = None
        self.goal: Vec3 | None = None
        self.path: list[Vec3] = []
        self.path_goal: Vec3 | None = None
        self._stuck_ref: tuple[Vec3, float] | None = None
        self._stuck_n = 0
        self._unstick_until = 0.0
        self._unstick_side = 1
        self.next_decision = 0.0
        self._exposure: dict[int, float] = {}
        self._noticed: dict[int, float] = {}  # enemy -> time noticed
        self._pending: _Pending | None = None
        self._engaged: int | None = None
        self._burst_left = 0
        self._shots = 0
        self._flicked = False
        self._last_fire_t = -1e9
        self._stop_until = 0.0
        self._hold_yaw: float | None = None
        self._micro_until = 0.0
        self._micro_dir = 0
        self._glance_until = 0.0
        self._glance_target: Vec3 | None = None
        self._last_t: float | None = None
        self._crouch_hold = False
        self._round_t0: float | None = None
        self.diverged = False
        self.divergence_reason = ""
        self.debug = AgentDebug()
        self.measure: dict[str, list[float]] = {"reaction": [], "first_shot_err": []}

    # ------------------------------------------------------------ lifecycle
    def on_round_start(self, assignment: Assignment | None) -> None:
        self.mem.reset_round()
        self.cog.on_round_start()
        self.assignment = assignment
        self.state = "follow_plan"
        self.goal = None
        self.path = []
        self._exposure.clear()
        self._noticed.clear()
        self._pending = None
        self._engaged = None
        self._hold_yaw = None
        self.next_decision = 0.0
        self._round_t0 = None
        self.diverged = False
        self.divergence_reason = ""

    def on_death(self) -> None:
        self.cog.on_death()

    def on_kill(self) -> None:
        self.cog.on_kill()

    # ----------------------------------------------------------------- main
    def think(self, obs: Observation, mk: MapKnowledge | None, comms: TeamComms | None = None) -> BotCommand:
        now = obs.time
        dt = 1.0 / 32.0 if self._last_t is None else max(1e-3, min(0.25, now - self._last_t))
        self._last_t = now
        cmd = BotCommand(slot=self.slot)
        if obs.round_phase in ("freeze", "warmup", "over"):
            self.aim.sync(obs.me.pitch, obs.me.yaw)
            cmd.debug_state = obs.round_phase
            return cmd

        # keep internal aim anchored to the real view if the executor drifted
        if abs(wrap180(obs.me.yaw - self.aim.yaw)) > 25 or abs(obs.me.pitch - self.aim.pitch) > 25:
            self.aim.sync(obs.me.pitch, obs.me.yaw)
        self.cog.step(dt)
        self.aim.set_fatigue(self.cog.fatigue + (1 - self.cog.attention) * 0.5)

        place_of = mk.place_of if mk else (lambda p: "")
        noticed_now = self._perceive(obs, dt)
        self.mem.update(obs, place_of, self.rng, noticed_now)
        if comms is not None:
            for e in obs.seen:
                if e.slot in noticed_now and self._noticed.get(e.slot, now) == now:
                    comms.report(now, self.slot, e.slot, e.pos)
        if obs.sounds or obs.damage:
            self.cog.stimulus(0.6 if obs.damage else 0.3)

        if self._combat(obs, cmd, now, dt):
            return cmd
        self._tactical(obs, mk, now)
        self._motor(obs, mk, cmd, now, dt)
        return cmd

    # ----------------------------------------------------------- perception
    def _perceive(self, obs: Observation, dt: float) -> set[int]:
        visible = {e.slot for e in obs.seen}
        for k in list(self._exposure):
            if k not in visible:
                del self._exposure[k]
                self._noticed.pop(k, None)
        noticed = set()
        for e in obs.seen:
            self._exposure[e.slot] = self._exposure.get(e.slot, 0.0) + dt
            if e.slot in self._noticed:
                noticed.add(e.slot)
                continue
            parts = bin(e.visible_mask).count("1")
            size = angular_size(BODY_RADIUS * max(0.35, parts / 6.0), max(1.0, e.distance))
            p = self.cog.detection_probability(e.eccentricity, size, dt) * self.level.detect_mult
            if self.rng.random() < min(1.0, p):
                self._noticed[e.slot] = obs.time
                noticed.add(e.slot)
        return noticed

    # --------------------------------------------------------------- combat
    def _combat(self, obs: Observation, cmd: BotCommand, now: float, dt: float) -> bool:
        seen = {e.slot: e for e in obs.seen if e.slot in self._noticed}
        if self._engaged is not None and self._engaged not in seen:
            # target lost: keep crosshair where it was last seen (pre-aim) for a moment
            self._engaged = None
            self._burst_left = 0
        if not seen:
            self._pending = None
            return False
        if self._engaged is None:
            if self._pending is None or self._pending.enemy not in seen:
                tgt = min(seen.values(), key=lambda e: e.eccentricity + e.distance / 400.0)
                expected = tgt.slot in self.mem.tracks  # pre-aimed / anticipated contact
                rt = self.cog.sample_reaction(tgt.eccentricity, len(seen), expected)
                self._pending = _Pending(tgt.slot, now + rt)
                self.measure["reaction"].append(rt)
            if now < self._pending.ready_at:
                # still reacting: body continues previous action, view unchanged
                cmd.debug_state = "reacting"
                pitch, yaw = self.aim.update(dt)
                cmd.pitch, cmd.yaw = pitch, yaw
                cmd.move_to = self.path[0] if self.path else None
                cmd.move_speed = "run"
                return True
            self._engaged = self._pending.enemy
            self._pending = None
            self._shots = 0
            self._flicked = False
            self.state = "engage"

        e = seen[self._engaged]
        head = e.visible_mask & VIS_HEAD and (e.distance < 1800 or obs.me.weapon in SNIPERS)
        lead = 0.04 + self.profile.aim.pursuit_lag_s * 0.3
        tz = e.pos.z + (64.0 if head else 46.0) - (0 if head else 6)
        target = Vec3(e.pos.x + e.vel.x * lead, e.pos.y + e.vel.y * lead, tz)
        gp, gy = angles_to(obs.me.eye, target)
        if not self._flicked or self.aim.error_to_goal() > 4.0:
            self.aim.look_at(gp, gy, flick=True)
            self._flicked = True
        else:
            self.aim.track(gp, gy, dt)
        pitch, yaw = self.aim.update(dt)
        cmd.pitch, cmd.yaw = pitch, yaw

        radius = HEAD_RADIUS if head else BODY_RADIUS
        tol = angular_size(radius, max(1.0, e.distance)) * 0.5 * (1.0 + 0.6 * self.profile.style.risk)
        err = math.hypot(pitch - gp, wrap180(yaw - gy))
        speed2d = obs.me.vel.length2d()

        # counter-strafe: stop before shooting (accuracy needs low speed)
        stops = self.rng.random() < self.profile.style.counter_strafe
        cmd.move_speed = "stop" if stops else "walk"
        cmd.move_to = None if stops else (self.path[0] if self.path else None)
        moving_ok = obs.me.weapon in SMGS or speed2d < 70 or not stops
        cmd.debug_state = f"engage:{e.slot}"
        if obs.me.clip <= 0:
            cmd.reload = obs.me.reserve > 0
            cmd.debug_state = "reload_in_fight"
            return True
        if err <= tol and moving_ok:
            if self._burst_left <= 0:
                self._burst_left = self._burst_len(obs.me.weapon, e.distance)
            if obs.me.weapon in SNIPERS or obs.me.weapon in PISTOLS:
                fire = now - self._last_fire_t > (0.9 if obs.me.weapon == "weapon_awp" else 0.22)
            else:
                fire = True
            if fire:
                if self._shots == 0:
                    self.measure["first_shot_err"].append(err)
                cmd.fire = True
                self._shots += 1
                self._burst_left -= 1
                self._last_fire_t = now
            if obs.me.weapon in SNIPERS and not obs.me.scoped and e.distance > 500:
                cmd.alt_fire = True
            if self._burst_left <= 0 and e.distance > 900:
                self._stop_until = now + self.rng.uniform(0.12, 0.3)  # reset recoil between bursts
        if self.profile.style.crouch_spray > self.rng.random() * 3 and self._shots > 3:
            cmd.crouch = True
        return True

    def _burst_len(self, weapon: str, dist: float) -> int:
        if weapon in SNIPERS or weapon in PISTOLS:
            return 1
        if dist > 1600:
            return self.rng.choice([1, 2])
        if dist > 900:
            return self.rng.randint(2, 5)
        return self.rng.randint(6, 14)

    # ------------------------------------------------------------- tactical
    def _replay(self, obs: Observation, now: float) -> bool:
        """Follow a recorded route while the match still looks like the recording."""
        a = self.assignment
        if a is None or not a.route or self.diverged:
            return False
        if self._round_t0 is None:
            self._round_t0 = now
        el = now - self._round_t0
        reason = ""
        if obs.damage:
            reason = "took damage"
        elif any(e.slot in self._noticed for e in obs.seen):
            reason = "enemy contact"
        elif self.mem.tracks:
            reason = "new information (radar/comms/sound)"
        else:
            # where should we be now according to the recording?
            pts = a.route
            target = pts[-1][1]
            for t, p in pts:
                if t >= el:
                    target = p
                    break
            if obs.me.pos.dist2d(target) > 450:
                reason = "fell behind the recorded route"
        if reason:
            self.diverged = True
            self.divergence_reason = reason
            self.goal = None
            return False
        nxt = a.route[-1][1]
        for t, p in a.route:
            if t >= el + 0.75:
                nxt = p
                break
        self.state = "replay"
        self.goal = nxt
        return True

    def _tactical(self, obs: Observation, mk: MapKnowledge | None, now: float) -> None:
        if self._replay(obs, now):
            return
        if self.assignment is not None and self.assignment.start_delay > 0:
            if self._round_t0 is None:
                self._round_t0 = now
            if now - self._round_t0 < self.assignment.start_delay and not obs.damage and not self.mem.tracks:
                self.state = "wait"
                self.goal = obs.me.pos
                return
        trigger = bool(obs.damage) or (self.goal is None)
        if now < self.next_decision and not trigger:
            return
        delay = self.profile.cognition.decision_delay_s * (0.6 + 0.8 * self.rng.random())
        self.next_decision = now + max(0.3, delay * 4.0)
        opts = self._options(obs, mk)
        if self.prior is not None and mk is not None and not obs.bomb_planted:
            try:
                intent = self.prior.predict(obs)
            except Exception:  # model problems must never stop the bot
                intent = {}
            self.debug.target = ",".join(f"{k}:{v:.2f}" for k, v in list(intent.items())[:3])
            for place, prob in list(intent.items())[:3]:
                if place == obs.me.place or prob < 0.12:
                    continue
                pos = pick_pos_in_place(mk, place, self.rng, obs.me.pos)
                if pos is None:
                    continue
                plan_weight = 0.55 if self.assignment is not None else 1.0
                # learned human movement intent competes with the scripted plan
                opts.append(Option("intent", compose(min(1.0, prob * 1.3), plan_weight, obs.me.health / 100.0), pos))
                break
        if not opts:
            return
        temp = self.level.temperature * (1.3 - 0.6 * self.cog.confidence)
        if self.rng.random() < self.level.mistake_rate:
            temp *= 3.0  # an occasional clearly sub-optimal choice
        pick = choose(opts, temp, self.rng, current=self.state, commitment=0.12)
        self.debug.reasons = {o.name: round(o.score, 3) for o in opts}
        if pick.name != self.state or pick.payload != self.goal:
            self.state = pick.name
            self.goal = pick.payload
            self.path = []
            self._hold_yaw = None

    def _options(self, obs: Observation, mk: MapKnowledge | None) -> list[Option]:
        st = self.profile.style
        me = obs.me
        opts: list[Option] = []
        a = self.assignment
        time_left = obs.time_left
        ratio = (obs.alive_allies + 0.5) / (obs.alive_enemies + 0.5)
        hp = me.health / 100.0

        # follow plan / hold
        if a is not None and a.final_pos is not None:
            at_final = me.pos.dist2d(a.final_pos) < 200
            go_phase = me.team == Team.CT or time_left <= a.go_time
            if not at_final:
                tgt = a.final_pos if go_phase else self._staging_point(mk, a)
                opts.append(Option("follow_plan", compose(0.75, 0.6 + 0.4 * self.level.coordination), tgt))
            opts.append(Option("hold", compose(0.55 + (0.3 if at_final else 0.0), 1.0 - 0.4 * st.aggression),
                               me.pos if at_final else a.final_pos))

        fresh = self.mem.freshest()
        if fresh is not None:
            age = obs.time - fresh.t
            inv = compose(linear(st.aggression, 0.0, 1.0) * 0.6 + 0.3, inverse(age, 1.0, 10.0),
                          linear(ratio, 0.5, 1.5), hp)
            opts.append(Option("investigate", inv, fresh.predicted(obs.time)))

        # trade: a teammate died recently near us -> push the trade
        if obs.killfeed and self.level.coordination > 0.3:
            dead_mates = [t for t in obs.teammates if not t.alive]
            if dead_mates:
                tgt = min(dead_mates, key=lambda t: t.pos.dist(me.pos))
                d = tgt.pos.dist(me.pos)
                opts.append(Option("trade", compose(st.teamplay, inverse(d, 300, 1600), self.level.coordination, hp), tgt.pos))

        # fall back after taking damage from an unseen direction / outnumbered
        if (obs.damage or ratio < 0.6) and mk is not None:
            fb = self._fallback_point(mk, me.pos)
            if fb is not None:
                opts.append(Option("fallback", compose(1.0 - st.risk * 0.6, inverse(hp, 0.2, 0.9) * 0.5 + 0.5, inverse(ratio, 0.4, 1.2)), fb))

        # objective
        if me.team == Team.T and mk is not None:
            if me.has_bomb and a is not None:
                site_c = mk.bombsite_center(a.final_place[-1]) if a.final_place.startswith("Bombsite") else None
                in_site = mk.in_bombsite(me.pos)
                if in_site:
                    opts.append(Option("plant", compose(0.95, linear(ratio, 0.3, 1.0) * 0.5 + 0.5), me.pos))
                elif site_c is not None:
                    opts.append(Option("carry_bomb", compose(0.7, inverse(time_left, 10, 60) * 0.5 + 0.5), site_c))
            if obs.bomb_dropped_pos is not None:
                # nearest living T goes for it; the others keep their jobs
                mates = [t for t in obs.teammates if t.alive and t.slot != me.slot]
                d_me = me.pos.dist(obs.bomb_dropped_pos)
                if all(t.pos.dist(obs.bomb_dropped_pos) >= d_me for t in mates):
                    opts.append(Option("fetch_bomb", compose(0.9, inverse(d_me, 400, 3000) * 0.4 + 0.6), obs.bomb_dropped_pos))
            if obs.bomb_planted and obs.bomb_pos_known is not None:
                opts.append(Option("guard_bomb", compose(0.85, 1.0 - 0.4 * st.aggression), obs.bomb_pos_known))
        if me.team == Team.CT and obs.bomb_planted:
            bp = obs.bomb_pos_known
            if bp is None and mk is not None and fresh is not None:
                bp = fresh.pos
            if bp is not None:
                close = me.pos.dist(bp) < 90
                opts.append(Option("defuse" if close else "retake", compose(0.9, linear(time_left, 5, 40) * 0.6 + 0.4), bp))
            else:
                # unknown site: rotate towards the nearest site to search
                if mk is not None and mk.bombsites:
                    near = min(mk.bombsites, key=lambda s: mk.bombsite_center(s).dist(me.pos))
                    opts.append(Option("retake", 0.6, mk.bombsite_center(near)))
            # can't make it: save
            if time_left < 6 and not me.has_defuser:
                opts.append(Option("save", 0.95, None))

        # CT rotate on team info (radar/comms contacts near the other site)
        if me.team == Team.CT and mk is not None and not obs.bomb_planted and fresh is not None:
            site = mk.in_bombsite(fresh.pos) or ""
            if site:
                c = mk.bombsite_center(site)
                if c and c.dist(me.pos) > 900:
                    opts.append(Option("rotate", compose(0.6 + 0.3 * st.teamplay, self.level.coordination), c))

        # lurk wanderers / late-round hunt when nothing else is going on
        if mk is not None and time_left < 35 and me.team == Team.T and not obs.bomb_planted and a is not None:
            site_c = mk.bombsite_center(a.final_place[-1]) if a.final_place.startswith("Bombsite") else None
            if site_c is not None:
                opts.append(Option("late_hit", compose(0.85, inverse(time_left, 5, 35)), site_c))
        if not opts:
            opts.append(Option("hold", 0.5, me.pos))
        return opts

    def _staging_point(self, mk: MapKnowledge | None, a: Assignment) -> Vec3 | None:
        """Before the execute time: wait one place short of the site."""
        if mk is None or len(a.waypoints) < 2:
            return a.final_pos
        stage = a.waypoints[max(0, len(a.waypoints) - 3)]
        return pick_pos_in_place(mk, stage, self.rng) or a.final_pos

    def _fallback_point(self, mk: MapKnowledge, pos: Vec3) -> Vec3 | None:
        here = mk.area_at(pos)
        if here is None:
            return None
        # move two hops away from where damage came from (opposite of last damage yaw)
        yaw = self.mem.last_damage_yaw
        best, best_s = None, -1e9
        for nb, _ in mk.edges.get(here.id, ()):
            for nb2, _ in mk.edges.get(nb, ()):
                c = mk.areas[nb2].center
                s = c.dist(pos)
                if yaw is not None:
                    _, y = angles_to(pos, c)
                    s += 400 * (abs(wrap180(y - yaw)) / 180.0)
                if s > best_s:
                    best, best_s = c, s
        return best

    # ---------------------------------------------------------------- motor
    def _motor(self, obs: Observation, mk: MapKnowledge | None, cmd: BotCommand, now: float, dt: float) -> None:
        me = obs.me
        st = self.profile.style
        cmd.debug_state = self.state
        goal = self.goal
        if self.state in ("plant", "defuse"):
            cmd.use = self.state == "defuse"
            cmd.fire = self.state == "plant"  # planting = attack with C4 selected
            cmd.weapon_slot = "bomb" if self.state == "plant" else None
            cmd.move_speed = "stop"
            cmd.crouch = self.state == "defuse" and self.rng.random() < 0.5
        elif self.state == "save" or goal is None:
            cmd.move_speed = "stop"
        else:
            if mk is not None and (not self.path or self.path_goal is None or self.path_goal.dist(goal) > 64):
                self.path = mk.path(me.pos, goal)
                self.path_goal = goal
            while self.path and me.pos.dist2d(self.path[0]) < 48:
                self.path.pop(0)
            arrive = not self.path or me.pos.dist2d(goal) < 72
            if self.state == "wait":
                cmd.move_speed = "stop"
            elif arrive and self.state in ("hold", "guard_bomb", "follow_plan"):
                self._hold_micro(cmd, now)
            else:
                cmd.move_to = self.path[0] if self.path else goal
                threat_close = any(t.pos.dist(me.pos) < 1100 for t in self.mem.tracks.values())
                cmd.move_speed = "walk" if (threat_close and self.rng.random() < st.walk_near_enemy) else "run"
                if self.state in ("hold",) and not arrive:
                    cmd.move_speed = "run"
        self._unstick(me, cmd, now)
        if now < self._stop_until:
            cmd.move_speed = "stop"
            cmd.move_to = None
        # reload when safe
        if me.clip >= 0 and me.reserve > 0 and not self.mem.tracks and self._needs_reload(me):
            cmd.reload = True
        self._gaze(obs, mk, cmd, now, dt)

    def _unstick(self, me, cmd: BotCommand, now: float) -> None:
        """Own-position progress check: a person who walks into a ledge or a
        door frame notices and corrects.  1 s without progress -> re-path;
        again -> jump with a sidestep; again -> skip the waypoint."""
        moving = cmd.move_to is not None and cmd.move_speed in ("run", "walk")
        if not moving:
            self._stuck_ref, self._stuck_n = None, 0
            return
        if self._stuck_ref is None or now - self._stuck_ref[1] > 1.0:
            if self._stuck_ref is not None and me.pos.dist2d(self._stuck_ref[0]) < 16.0:
                self._stuck_n += 1
                if self._stuck_n == 1:
                    self.path = []
                elif self._stuck_n == 2:
                    self._unstick_until = now + 0.4
                    self._unstick_side = self.rng.choice([-1, 1])
                elif self.path:
                    self.path.pop(0)
                    self._stuck_n = 0
            elif self._stuck_ref is not None:
                self._stuck_n = 0
            self._stuck_ref = (me.pos, now)
        if now < self._unstick_until and cmd.move_to is not None:
            yaw = math.atan2(cmd.move_to.y - me.pos.y, cmd.move_to.x - me.pos.x) + self._unstick_side * math.pi / 2
            cmd.move_to = Vec3(me.pos.x + 60 * math.cos(yaw), me.pos.y + 60 * math.sin(yaw), me.pos.z)
            cmd.jump = True
            cmd.debug_state = "unstick"

    def _hold_micro(self, cmd: BotCommand, now: float) -> None:
        """Holding still is never perfectly still: small shifts and re-checks."""
        st = self.profile.style
        if now > self._micro_until:
            self._micro_until = now + self.rng.uniform(1.5, 5.0) / max(0.2, st.reposition_rate * 3)
            self._micro_dir = self.rng.choice([-1, 0, 0, 1])
            self._crouch_hold = self.rng.random() < 0.15
        if self._micro_dir != 0 and self.goal is not None:
            yaw = math.radians(self.aim.yaw + 90 * self._micro_dir)
            cmd.move_to = Vec3(self.goal.x + 40 * math.cos(yaw), self.goal.y + 40 * math.sin(yaw), self.goal.z)
            cmd.move_speed = "walk"
        else:
            cmd.move_speed = "stop"
        cmd.crouch = self._crouch_hold

    def _needs_reload(self, me) -> bool:
        if me.weapon in SNIPERS:
            return me.clip <= 2
        if me.weapon in PISTOLS:
            return me.clip <= 3
        return me.clip <= 10

    def _gaze(self, obs: Observation, mk: MapKnowledge | None, cmd: BotCommand, now: float, dt: float) -> None:
        me = obs.me
        eye = me.eye
        target: Vec3 | None = None
        # 1) pre-aim the freshest remembered enemy (crosshair at head height)
        fresh = self.mem.freshest()
        if fresh is not None and obs.time - fresh.t < 4.0:
            p = fresh.predicted(obs.time)
            target = Vec3(p.x, p.y, p.z + 64.0)
        # 2) recent damage direction
        elif self.mem.last_damage_yaw is not None and obs.time - self.mem.last_damage_t < 2.0:
            yaw = math.radians(self.mem.last_damage_yaw)
            target = Vec3(eye.x + 600 * math.cos(yaw), eye.y + 600 * math.sin(yaw), eye.z)
        # 3) occasional glance at a likely threat place (popularity/threat/opponent habits)
        elif now < self._glance_until and self._glance_target is not None:
            target = self._glance_target
        elif mk is not None and self.rng.random() < dt * 0.6:
            g = self._pick_glance(obs, mk)
            if g is not None:
                self._glance_target = g
                self._glance_until = now + self.rng.uniform(0.4, 1.2)
                target = g
        # 4) holding: look toward the assigned hold place; moving: look ahead
        if target is None:
            if self.state in ("hold", "wait") and self.assignment is not None and self.assignment.hold_pos_look is not None:
                target = self.assignment.hold_pos_look
            elif self.state == "hold" and self.assignment is not None and mk is not None:
                if self._hold_yaw is None:
                    hp = pick_pos_in_place(mk, self.assignment.hold_place, self.rng, me.pos)
                    if hp is not None and hp.dist(me.pos) > 100:
                        self._hold_yaw = angles_to(eye, Vec3(hp.x, hp.y, hp.z + 64))[1]
                    else:
                        self._hold_yaw = me.yaw
                yaw = math.radians(self._hold_yaw)
                target = Vec3(eye.x + 500 * math.cos(yaw), eye.y + 500 * math.sin(yaw), eye.z)
            elif len(self.path) >= 1:
                ahead = self.path[min(1, len(self.path) - 1)]
                target = Vec3(ahead.x, ahead.y, ahead.z + 64.0)
        if target is not None and target.dist2d(eye) > 32:
            gp, gy = angles_to(eye, target)
            gp += self.profile.aim.placement_pitch_bias
            self.aim.look_at(gp, gy, flick=True)
        pitch, yaw = self.aim.update(dt)
        cmd.pitch, cmd.yaw = pitch, yaw

    def _pick_glance(self, obs: Observation, mk: MapKnowledge) -> Vec3 | None:
        me = obs.me
        side = "T" if me.team == Team.CT else "CT"  # where would ENEMIES be
        here = mk.area_at(me.pos)
        if here is None:
            return None
        cands: list[tuple[float, Vec3]] = []
        frontier = [here.id]
        seen = {here.id}
        for _ in range(4):  # nearby areas within 4 hops
            nxt = []
            for a in frontier:
                for b, _ in mk.edges.get(a, ()):
                    if b not in seen:
                        seen.add(b)
                        nxt.append(b)
            frontier = nxt
        for aid in seen:
            ar = mk.areas[aid]
            if ar.center.dist(me.pos) < 250:
                continue
            w = 0.05 + mk.place_weight(side, ar.place) + self.mem.threat.get(ar.place, 0.0)
            cands.append((w, Vec3(ar.center.x, ar.center.y, ar.center.z + 64.0)))
        if not cands:
            return None
        ws = [c[0] for c in cands]
        return self.rng.choices([c[1] for c in cands], weights=ws, k=1)[0]
