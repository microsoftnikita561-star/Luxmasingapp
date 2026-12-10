"""Data model shared by the brain.

There are two strictly separated families of types:

* ``WorldState`` / ``PlayerState`` — the full authoritative server truth sent
  by the plugin.  Only ``phantom.perception`` may read it.
* ``Observation`` and friends — what ONE bot is allowed to know.  Everything in
  ``phantom.decision``, ``phantom.humanize`` and ``phantom.memory`` works on
  observations only.  ``tests/test_fairplay.py`` enforces this statically and
  dynamically.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from .geometry import Vec3


class Team(IntEnum):
    NONE = 0
    SPECTATOR = 1
    T = 2
    CT = 3

    @property
    def enemy(self) -> "Team":
        return Team.CT if self == Team.T else Team.T


# Bits of the visibility mask produced by engine ray traces in the plugin.
VIS_HEAD = 1
VIS_CHEST = 2
VIS_PELVIS = 4
VIS_LEFT = 8
VIS_RIGHT = 16
VIS_FEET = 32
VIS_ALL = 63


@dataclass(slots=True)
class PlayerState:
    slot: int
    name: str
    is_bot: bool
    team: Team
    alive: bool
    pos: Vec3
    vel: Vec3 = field(default_factory=Vec3)
    pitch: float = 0.0
    yaw: float = 0.0
    eye_height: float = 64.0
    health: int = 100
    armor: int = 0
    helmet: bool = False
    weapon: str = ""
    clip: int = 0
    reserve: int = 0
    money: int = 0
    flash: float = 0.0  # remaining full-blind seconds (FlashDuration based)
    ducking: bool = False
    scoped: bool = False
    place: str = ""
    has_bomb: bool = False
    has_defuser: bool = False
    weapons: list[str] = field(default_factory=list)

    @property
    def eye(self) -> Vec3:
        return Vec3(self.pos.x, self.pos.y, self.pos.z + self.eye_height)

    @staticmethod
    def from_json(d: dict[str, Any]) -> "PlayerState":
        return PlayerState(
            slot=int(d["slot"]),
            name=str(d.get("name", "")),
            is_bot=bool(d.get("is_bot", False)),
            team=Team(int(d.get("team", 0))),
            alive=bool(d.get("alive", False)),
            pos=Vec3.of(d.get("pos", (0, 0, 0))),
            vel=Vec3.of(d.get("vel", (0, 0, 0))),
            pitch=float(d.get("pitch", 0.0)),
            yaw=float(d.get("yaw", 0.0)),
            eye_height=float(d.get("eye_height", 64.0)),
            health=int(d.get("health", 0)),
            armor=int(d.get("armor", 0)),
            helmet=bool(d.get("helmet", False)),
            weapon=str(d.get("weapon", "")),
            clip=int(d.get("clip", 0)),
            reserve=int(d.get("reserve", 0)),
            money=int(d.get("money", 0)),
            flash=float(d.get("flash", 0.0)),
            ducking=bool(d.get("ducking", False)),
            scoped=bool(d.get("scoped", False)),
            place=str(d.get("place", "")),
            has_bomb=bool(d.get("has_bomb", False)),
            has_defuser=bool(d.get("has_defuser", False)),
            weapons=list(d.get("weapons", [])),
        )


@dataclass(slots=True)
class GameEvent:
    type: str
    tick: int
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Smoke:
    pos: Vec3
    started: float  # server time
    radius: float = 144.0  # approx. bloomed CS2 smoke radius, see ARCHITECTURE.md


@dataclass(slots=True)
class RoundInfo:
    phase: str = "live"  # warmup|freeze|live|over
    time_left: float = 115.0
    number: int = 0
    score_t: int = 0
    score_ct: int = 0
    bomb_state: str = "carried"  # carried|dropped|planted|defused|exploded|none
    bomb_pos: Vec3 | None = None
    bomb_site: str = ""


@dataclass(slots=True)
class WorldState:
    """FULL server truth. Never hand this to decision code."""

    tick: int
    time: float
    map_name: str
    round: RoundInfo
    players: dict[int, PlayerState]
    # (observer_slot, target_slot) -> mask of target body points visible from
    # observer's eye, as computed by engine traces (Trace.TraceEndShape).
    visibility: dict[tuple[int, int], int] = field(default_factory=dict)
    smokes: list[Smoke] = field(default_factory=list)
    events: list[GameEvent] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        """Same wire format as the plugin's SnapshotBuilder (used by test harnesses)."""
        r = self.round
        bomb: dict[str, Any] = {"state": r.bomb_state}
        if r.bomb_pos is not None:
            bomb["pos"] = r.bomb_pos.to_list()
        if r.bomb_site:
            bomb["site"] = r.bomb_site
        return {
            "type": "snapshot", "tick": self.tick, "time": self.time, "map": self.map_name,
            "round": {"phase": r.phase, "time_left": r.time_left, "number": r.number, "score_t": r.score_t,
                      "score_ct": r.score_ct, "bomb": bomb},
            "players": [{
                "slot": p.slot, "name": p.name, "is_bot": p.is_bot, "team": int(p.team), "alive": p.alive,
                "pos": p.pos.to_list(), "vel": p.vel.to_list(), "pitch": p.pitch, "yaw": p.yaw,
                "eye_height": p.eye_height, "health": p.health, "armor": p.armor, "helmet": p.helmet,
                "weapon": p.weapon, "clip": p.clip, "reserve": p.reserve, "money": p.money, "flash": p.flash,
                "ducking": p.ducking, "scoped": p.scoped, "place": p.place, "has_bomb": p.has_bomb,
                "has_defuser": p.has_defuser, "weapons": list(p.weapons)} for p in self.players.values()],
            "visibility": [[a, b, m] for (a, b), m in self.visibility.items()],
            "smokes": [{"pos": s.pos.to_list(), "started": s.started} for s in self.smokes],
            "events": [{"type": e.type, "tick": e.tick, **{k: v for k, v in e.data.items() if k not in ("type", "tick")}}
                       for e in self.events],
        }

    @staticmethod
    def from_json(d: dict[str, Any]) -> "WorldState":
        r = d.get("round", {})
        bomb = r.get("bomb", {}) or {}
        players = {}
        for p in d.get("players", []):
            ps = PlayerState.from_json(p)
            players[ps.slot] = ps
        vis = {}
        for item in d.get("visibility", []):
            vis[(int(item[0]), int(item[1]))] = int(item[2])
        return WorldState(
            tick=int(d.get("tick", 0)),
            time=float(d.get("time", 0.0)),
            map_name=str(d.get("map", "")),
            round=RoundInfo(
                phase=str(r.get("phase", "live")),
                time_left=float(r.get("time_left", 0.0)),
                number=int(r.get("number", 0)),
                score_t=int(r.get("score_t", 0)),
                score_ct=int(r.get("score_ct", 0)),
                bomb_state=str(bomb.get("state", "none")),
                bomb_pos=Vec3.of(bomb["pos"]) if bomb.get("pos") else None,
                bomb_site=str(bomb.get("site", "")),
            ),
            players=players,
            visibility=vis,
            smokes=[Smoke(Vec3.of(s["pos"]), float(s.get("started", 0.0))) for s in d.get("smokes", [])],
            events=[GameEvent(str(e.get("type")), int(e.get("tick", 0)), dict(e)) for e in d.get("events", [])],
        )


# --------------------------------------------------------------------------
# What a single bot may know.
# --------------------------------------------------------------------------


@dataclass(slots=True)
class SelfView:
    slot: int
    team: Team
    pos: Vec3
    vel: Vec3
    pitch: float
    yaw: float
    eye_height: float
    health: int
    armor: int
    helmet: bool
    weapon: str
    clip: int
    reserve: int
    money: int
    flash: float
    ducking: bool
    scoped: bool
    place: str
    has_bomb: bool
    has_defuser: bool
    weapons: list[str]

    @property
    def eye(self) -> Vec3:
        return Vec3(self.pos.x, self.pos.y, self.pos.z + self.eye_height)


@dataclass(slots=True)
class TeammateView:
    """Teammates are shown on the radar/HUD, so their state is fair to know."""

    slot: int
    name: str
    alive: bool
    pos: Vec3
    health: int
    weapon: str
    has_bomb: bool
    place: str


@dataclass(slots=True)
class SeenEnemy:
    """An enemy this bot currently perceives with its own eyes."""

    slot: int
    pos: Vec3
    vel: Vec3
    visible_mask: int
    weapon: str
    eccentricity: float  # degrees between crosshair and target
    distance: float
    yaw: float  # body facing is visible on the model


@dataclass(slots=True)
class RadarContact:
    """Enemy spotted by a teammate and shown on the team radar (2D only)."""

    slot: int
    x: float
    y: float
    age: float


@dataclass(slots=True)
class HeardSound:
    kind: str  # footstep|weapon_fire|reload|jump|bomb_beep|defuse|plant
    est_pos: Vec3  # perceived position (with localisation error)
    loudness: float  # 0..1
    team_hint: Team | None  # only known for own-team sounds (teammates on radar)


@dataclass(slots=True)
class DamageCue:
    from_yaw: float  # perceived direction of incoming damage
    amount: int


@dataclass(slots=True)
class Observation:
    tick: int
    time: float
    map_name: str
    me: SelfView
    teammates: list[TeammateView]
    seen: list[SeenEnemy]
    radar: list[RadarContact]
    sounds: list[HeardSound]
    damage: list[DamageCue]
    round_phase: str
    time_left: float
    alive_allies: int
    alive_enemies: int  # scoreboard is public
    score_us: int
    score_them: int
    bomb_planted: bool
    bomb_site_known: str  # '' unless legitimately known
    bomb_pos_known: Vec3 | None
    smokes: list[Smoke]
    killfeed: list[dict[str, Any]]
    # Terrorists see a dropped bomb on their radar (public to the T side only).
    bomb_dropped_pos: Vec3 | None = None


@dataclass(slots=True)
class BotCommand:
    """What the brain asks the plugin to do for one bot this update."""

    slot: int
    # Navigation intent: a world point the bot should move towards (native
    # pathfinding or brain path following, decided by the executor mode).
    move_to: Vec3 | None = None
    move_speed: str = "run"  # run|walk|crouch|stop
    # Desired view angles for this update (already humanised).
    pitch: float | None = None
    yaw: float | None = None
    fire: bool = False
    alt_fire: bool = False
    jump: bool = False
    crouch: bool = False
    reload: bool = False
    use: bool = False
    weapon_slot: str | None = None  # primary|secondary|knife|grenade|bomb
    buy: list[str] = field(default_factory=list)
    say_team: str | None = None
    debug_state: str = ""

    @staticmethod
    def from_json(d: dict[str, Any]) -> "BotCommand":
        btn = set(d.get("buttons", []))
        ang = d.get("angles")
        return BotCommand(
            slot=int(d["slot"]), move_to=Vec3.of(d["move_to"]) if d.get("move_to") else None,
            move_speed=str(d.get("speed", "run")), pitch=float(ang[0]) if ang else None, yaw=float(ang[1]) if ang else None,
            fire="fire" in btn, alt_fire="alt_fire" in btn, jump="jump" in btn, crouch="crouch" in btn,
            reload="reload" in btn, use="use" in btn, weapon_slot=d.get("weapon_slot"), buy=list(d.get("buy", [])),
            say_team=d.get("say_team"), debug_state=str(d.get("state", "")),
        )

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"slot": self.slot, "speed": self.move_speed, "state": self.debug_state}
        if self.move_to is not None:
            d["move_to"] = self.move_to.to_list()
        if self.pitch is not None and self.yaw is not None:
            d["angles"] = [round(self.pitch, 3), round(self.yaw, 3)]
        btn = []
        for name in ("fire", "alt_fire", "jump", "crouch", "reload", "use"):
            if getattr(self, name):
                btn.append(name)
        d["buttons"] = btn
        if self.weapon_slot:
            d["weapon_slot"] = self.weapon_slot
        if self.buy:
            d["buy"] = self.buy
        if self.say_team:
            d["say_team"] = self.say_team
        return d
