"""Fair-play observation layer.

This is the ONLY place in the brain that reads ``WorldState``.  It turns the
full server truth into what one bot could legitimately know:

* enemies: only if the engine ray traces (computed by the plugin from this
  bot's eye) reach at least one body point, the target is inside the field of
  view, the line of sight does not cross an active smoke, and the bot is not
  blinded;
* radar: enemies currently seen by a living teammate (this is what the in-game
  radar shows), 2D only;
* sounds: audible events within hearing range, with distance-dependent
  localisation error.  The *emitter identity* of enemy sounds is never exposed;
* everything public: own state, teammates, timer, alive counts, score,
  kill feed.

The invariance tests in ``tests/test_fairplay.py`` move hidden enemies around
and assert that the resulting observation is bit-for-bit identical.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..core.geometry import angles_to, angular_distance, segment_sphere_intersects, wrap180, Vec3
from ..core.types import (
    DamageCue,
    HeardSound,
    Observation,
    PlayerState,
    RadarContact,
    SeenEnemy,
    SelfView,
    TeammateView,
    Team,
    WorldState,
    VIS_ALL,
)


@dataclass
class PerceptionConfig:
    # CS2 default horizontal FOV on 16:9 is ~106 deg (90 deg at 4:3).  We use
    # half of that plus a small peripheral band in which detection is harder
    # (handled by humanize.detection, not here).
    half_fov_h: float = 53.0
    half_fov_v: float = 37.0
    # A bot is treated as fully blind while FlashDuration-derived blindness is
    # above this many seconds.
    flash_blind_threshold: float = 0.6
    # Hearing ranges in world units.  These are tunable estimates, NOT engine
    # constants; see TROUBLESHOOTING.md "calibrating hearing".
    hearing: dict[str, float] = field(
        default_factory=lambda: {
            "footstep": 1100.0,
            "jump": 900.0,
            "land": 900.0,
            "weapon_fire": 2800.0,
            "weapon_fire_silenced": 600.0,
            "reload": 600.0,
            "bomb_beep": 1500.0,
            "defuse": 900.0,
            "plant": 900.0,
            "grenade_bounce": 900.0,
        }
    )
    # Localisation error: angular std (deg) grows with distance.
    sound_angle_err_base: float = 6.0
    sound_angle_err_per_1000u: float = 10.0
    sound_range_err_frac: float = 0.25
    radar_enabled: bool = True


SILENCED = {"weapon_m4a1_silencer", "weapon_usp_silencer"}


class ObservationBuilder:
    """Builds per-bot observations from the full world state."""

    def __init__(self, cfg: PerceptionConfig | None = None, seed: int | None = None):
        self.cfg = cfg or PerceptionConfig()
        self._rng = random.Random(seed)
        self._killfeed: list[dict] = []
        self._last_round = -1
        self._bomb_site_known: dict[int, str] = {}
        self._bomb_pos_known: dict[int, Vec3] = {}

    # ------------------------------------------------------------------ utils
    def _in_fov(self, me: PlayerState, target_point: Vec3) -> tuple[bool, float]:
        p, y = angles_to(me.eye, target_point)
        dyaw = abs(wrap180(y - me.yaw))
        dpitch = abs(p - me.pitch)
        ecc = angular_distance(me.pitch, me.yaw, p, y)
        return (dyaw <= self.cfg.half_fov_h and dpitch <= self.cfg.half_fov_v), ecc

    def _smoked(self, world: WorldState, a: Vec3, b: Vec3) -> bool:
        for s in world.smokes:
            # A bloomed smoke blocks sight through its volume.
            if segment_sphere_intersects(a, b, Vec3(s.pos.x, s.pos.y, s.pos.z + 40.0), s.radius):
                return True
        return False

    def can_see(self, world: WorldState, observer: PlayerState, target: PlayerState) -> tuple[bool, float]:
        """Engine LOS + FOV + smoke + flash.  Returns (visible, eccentricity)."""
        if not observer.alive or not target.alive:
            return False, 180.0
        mask = world.visibility.get((observer.slot, target.slot), 0) & VIS_ALL
        if mask == 0:
            return False, 180.0
        if observer.flash > self.cfg.flash_blind_threshold:
            return False, 180.0
        chest = Vec3(target.pos.x, target.pos.y, target.pos.z + target.eye_height * 0.75)
        ok, ecc = self._in_fov(observer, chest)
        if not ok:
            return False, ecc
        if self._smoked(world, observer.eye, chest):
            return False, ecc
        return True, ecc

    # ------------------------------------------------------------------ main
    def build(self, world: WorldState, slot: int) -> Observation:
        me = world.players[slot]
        team = me.team
        enemy_team = team.enemy

        if world.round.number != self._last_round:
            self._last_round = world.round.number
            self._killfeed.clear()
            self._bomb_site_known.clear()
            self._bomb_pos_known.clear()

        allies = [p for p in world.players.values() if p.team == team and p.slot != slot]
        enemies = [p for p in world.players.values() if p.team == enemy_team]

        seen: list[SeenEnemy] = []
        for e in enemies:
            vis, ecc = self.can_see(world, me, e)
            if vis:
                seen.append(
                    SeenEnemy(
                        slot=e.slot,
                        pos=e.pos,
                        vel=e.vel,
                        visible_mask=world.visibility.get((me.slot, e.slot), 0),
                        weapon=e.weapon,
                        eccentricity=ecc,
                        distance=me.eye.dist(e.pos),
                        yaw=e.yaw,
                    )
                )

        radar: list[RadarContact] = []
        if self.cfg.radar_enabled:
            seen_slots = {s.slot for s in seen}
            for e in enemies:
                if e.slot in seen_slots:
                    continue
                for a in allies:
                    if a.alive and self.can_see(world, a, e)[0]:
                        radar.append(RadarContact(e.slot, e.pos.x, e.pos.y, 0.0))
                        break

        sounds = self._hear(world, me)
        damage = self._damage_cues(world, me)

        for ev in world.events:
            if ev.type == "player_death":
                self._killfeed.append(
                    {
                        "victim": ev.data.get("victim_name", ""),
                        "attacker": ev.data.get("attacker_name", ""),
                        "weapon": ev.data.get("weapon", ""),
                        "headshot": bool(ev.data.get("headshot", False)),
                    }
                )

        planted = world.round.bomb_state == "planted"
        site_known, pos_known = self._bomb_knowledge(world, me, planted, sounds)

        return Observation(
            tick=world.tick,
            time=world.time,
            map_name=world.map_name,
            me=SelfView(
                slot=me.slot, team=me.team, pos=me.pos, vel=me.vel, pitch=me.pitch, yaw=me.yaw,
                eye_height=me.eye_height, health=me.health, armor=me.armor, helmet=me.helmet,
                weapon=me.weapon, clip=me.clip, reserve=me.reserve, money=me.money, flash=me.flash,
                ducking=me.ducking, scoped=me.scoped, place=me.place, has_bomb=me.has_bomb,
                has_defuser=me.has_defuser, weapons=list(me.weapons),
            ),
            teammates=[
                TeammateView(a.slot, a.name, a.alive, a.pos, a.health, a.weapon, a.has_bomb, a.place)
                for a in allies
            ],
            seen=seen,
            radar=radar,
            sounds=sounds,
            damage=damage,
            round_phase=world.round.phase,
            time_left=world.round.time_left,
            alive_allies=sum(1 for a in allies if a.alive) + (1 if me.alive else 0),
            alive_enemies=sum(1 for e in enemies if e.alive),
            score_us=world.round.score_t if team == Team.T else world.round.score_ct,
            score_them=world.round.score_ct if team == Team.T else world.round.score_t,
            bomb_planted=planted,
            bomb_site_known=site_known,
            bomb_pos_known=pos_known,
            bomb_dropped_pos=(world.round.bomb_pos if team == Team.T and world.round.bomb_state == "dropped" else None),
            smokes=list(world.smokes),
            killfeed=list(self._killfeed[-10:]),
        )

    # ---------------------------------------------------------------- sounds
    def _hear(self, world: WorldState, me: PlayerState) -> list[HeardSound]:
        out: list[HeardSound] = []
        for ev in world.events:
            kind = ev.type
            if kind not in ("footstep", "jump", "land", "weapon_fire", "reload", "bomb_beep",
                            "defuse", "plant", "grenade_bounce", "sound"):
                continue
            src_slot = ev.data.get("slot")
            if src_slot == me.slot:
                continue
            pos = ev.data.get("pos")
            if pos is None:
                continue
            src = Vec3.of(pos)
            key = kind
            if kind == "weapon_fire" and ev.data.get("weapon") in SILENCED:
                key = "weapon_fire_silenced"
            # Prefer the game's own audible radius (EventPlayerSound.Radius) when present.
            rng = float(ev.data["radius"]) if ev.data.get("radius") else self.cfg.hearing.get(key, 0.0)
            d = me.eye.dist(src)
            if d > rng:
                continue
            loud = max(0.0, 1.0 - d / rng)
            # Localisation error: perceived bearing and range are noisy.
            _, true_yaw = angles_to(me.eye, src)
            ang_sd = self.cfg.sound_angle_err_base + self.cfg.sound_angle_err_per_1000u * d / 1000.0
            yaw = math.radians(true_yaw + self._rng.gauss(0.0, ang_sd))
            r = max(50.0, d * (1.0 + self._rng.gauss(0.0, self.cfg.sound_range_err_frac)))
            est = Vec3(me.eye.x + r * math.cos(yaw), me.eye.y + r * math.sin(yaw), src.z)
            src_player = world.players.get(src_slot) if src_slot is not None else None
            team_hint = src_player.team if (src_player and src_player.team == me.team) else None
            out.append(HeardSound(kind, est, loud, team_hint))
        return out

    def _damage_cues(self, world: WorldState, me: PlayerState) -> list[DamageCue]:
        out = []
        for ev in world.events:
            if ev.type != "player_hurt" or ev.data.get("victim") != me.slot:
                continue
            att = world.players.get(ev.data.get("attacker"))
            if att is None:
                continue
            _, yaw = angles_to(me.eye, att.eye)
            # The HUD damage indicator is coarse (quadrant-like): +-25 deg noise.
            out.append(DamageCue(wrap180(yaw + self._rng.gauss(0.0, 25.0)), int(ev.data.get("damage", 0))))
        return out

    def _bomb_knowledge(self, world, me, planted, sounds) -> tuple[str, Vec3 | None]:
        if not planted:
            return "", None
        if me.team == Team.T:
            # Terrorists see the planted bomb on their radar.
            return world.round.bomb_site, world.round.bomb_pos
        # CT: known only if seen directly or the beep was heard.
        bp = world.round.bomb_pos
        if bp is not None:
            ok, _ = self._in_fov(me, bp)
            seen_flag = world.visibility.get((me.slot, -1), 0) > 0  # -1 = bomb entity
            if ok and seen_flag:
                self._bomb_pos_known[me.slot] = bp
                self._bomb_site_known[me.slot] = world.round.bomb_site
        for s in sounds:
            if s.kind == "bomb_beep" and me.slot not in self._bomb_site_known:
                self._bomb_site_known[me.slot] = "?"
                self._bomb_pos_known[me.slot] = s.est_pos
        return self._bomb_site_known.get(me.slot, ""), self._bomb_pos_known.get(me.slot)
