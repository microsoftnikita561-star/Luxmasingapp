"""Short-term memory and belief state of one bot (built from observations only)."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..core.geometry import Vec3
from ..core.types import Observation


@dataclass
class EnemyTrack:
    slot: int
    pos: Vec3
    vel: Vec3
    t: float
    source: str  # seen|radar|comms|sound
    weapon: str = ""

    def predicted(self, now: float) -> Vec3:
        dt = min(1.5, max(0.0, now - self.t))
        return self.pos + self.vel * dt


@dataclass
class SoundTrace:
    kind: str
    pos: Vec3
    t: float
    loudness: float


@dataclass
class Memory:
    """What the bot remembers.  Decays with time; capacity is limited."""

    capacity: int = 6
    forget_s: float = 12.0
    tracks: dict[int, EnemyTrack] = field(default_factory=dict)
    sounds: list[SoundTrace] = field(default_factory=list)
    # Place -> threat estimate in [0, 1].
    threat: dict[str, float] = field(default_factory=dict)
    last_damage_yaw: float | None = None
    last_damage_t: float = -1e9
    dead_enemies: int = 0

    def reset_round(self) -> None:
        self.tracks.clear()
        self.sounds.clear()
        self.threat.clear()
        self.last_damage_yaw = None
        self.dead_enemies = 0

    def update(self, obs: Observation, place_of, rng: random.Random, noticed: set[int]) -> None:
        now = obs.time
        for e in obs.seen:
            if e.slot in noticed:
                self.tracks[e.slot] = EnemyTrack(e.slot, e.pos, e.vel, now, "seen", e.weapon)
        for r in obs.radar:
            old = self.tracks.get(r.slot)
            if old is None or old.source != "seen" or now - old.t > 0.5:
                z = old.pos.z if old else obs.me.pos.z
                self.tracks[r.slot] = EnemyTrack(r.slot, Vec3(r.x, r.y, z), Vec3(), now, "radar")
        for s in obs.sounds:
            if s.team_hint is None:  # cannot be a teammate (teammates are on radar)
                self.sounds.append(SoundTrace(s.kind, s.est_pos, now, s.loudness))
        for d in obs.damage:
            self.last_damage_yaw = d.from_yaw
            self.last_damage_t = now
        # forget
        self.tracks = {k: v for k, v in self.tracks.items() if now - v.t < self.forget_s}
        self.sounds = [s for s in self.sounds if now - s.t < 6.0][-self.capacity * 3 :]
        if len(self.tracks) > self.capacity:  # limited working memory: drop the oldest
            for k in sorted(self.tracks, key=lambda k: self.tracks[k].t)[: len(self.tracks) - self.capacity]:
                del self.tracks[k]
        # threat map: decays, refreshed by evidence
        for k in list(self.threat):
            self.threat[k] *= math.exp(-0.15 * 0.0625)
            if self.threat[k] < 0.02:
                del self.threat[k]
        for t in self.tracks.values():
            p = place_of(t.pos)
            if p:
                self.threat[p] = min(1.0, self.threat.get(p, 0.0) + (0.5 if t.source == "seen" else 0.25))
        for s in self.sounds[-4:]:
            p = place_of(s.pos)
            if p:
                self.threat[p] = min(1.0, self.threat.get(p, 0.0) + 0.1 * s.loudness)

    def receive_callout(self, slot: int, pos: Vec3, t: float) -> None:
        old = self.tracks.get(slot)
        if old is None or old.t < t:
            self.tracks[slot] = EnemyTrack(slot, pos, Vec3(), t, "comms")

    def freshest(self) -> EnemyTrack | None:
        if not self.tracks:
            return None
        return max(self.tracks.values(), key=lambda t: t.t)


class TeamComms:
    """Delayed, lossy information sharing between bots of the same team.

    Simulates voice callouts: a bot that *noticed* an enemy reports the
    place after a human-like delay; occasionally a callout is skipped.
    """

    def __init__(self, rng: random.Random, delay=(0.35, 1.2), drop_p: float = 0.1):
        self.rng = rng
        self.delay = delay
        self.drop_p = drop_p
        self._queue: list[tuple[float, int, int, Vec3, float]] = []  # due, from_slot, enemy, pos, seen_t

    def report(self, now: float, from_slot: int, enemy_slot: int, pos: Vec3) -> None:
        if self.rng.random() < self.drop_p:
            return
        due = now + self.rng.uniform(*self.delay)
        self._queue.append((due, from_slot, enemy_slot, pos, now))

    def deliver(self, now: float) -> list[tuple[int, int, Vec3, float]]:
        out, keep = [], []
        for item in self._queue:
            (out if item[0] <= now else keep).append(item)
        self._queue = keep
        return [(f, e, p, t) for _, f, e, p, t in out]


class OpponentModel:
    """Learns the HUMAN player's habits from what bots legitimately observed.

    Counts, per map side, the places where the user was seen by bots or where
    the user got kills/died (kill feed + the victim's own last view).  A
    Dirichlet prior keeps early estimates conservative.  Persisted by the
    stats DB so adaptation carries across sessions.
    """

    def __init__(self, prior: float = 1.0):
        self.prior = prior
        self.counts: dict[str, dict[str, float]] = {}  # "map:side" -> place -> count

    def observe(self, map_name: str, side: str, place: str, w: float = 1.0) -> None:
        if not place:
            return
        key = f"{map_name}:{side}"
        self.counts.setdefault(key, {})
        self.counts[key][place] = self.counts[key].get(place, 0.0) + w

    def probability(self, map_name: str, side: str, place: str, places: list[str]) -> float:
        c = self.counts.get(f"{map_name}:{side}", {})
        tot = sum(c.values()) + self.prior * max(1, len(places))
        return (c.get(place, 0.0) + self.prior) / tot

    def top(self, map_name: str, side: str, n: int = 3) -> list[tuple[str, float]]:
        c = self.counts.get(f"{map_name}:{side}", {})
        return sorted(c.items(), key=lambda kv: -kv[1])[:n]
