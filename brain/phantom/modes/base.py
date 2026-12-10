"""Training-mode framework.

A mode produces ``AttemptSpec``s: who stands where (positions sampled from
REAL nav areas of named places), with which equipment, and what each bot
intends (``Assignment`` directives for the autonomous agents).  The session
controller turns specs into plugin actions and detects the outcome.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..core.geometry import Vec3, angles_to
from ..core.types import Team
from ..decision.team import Assignment
from ..maps.knowledge import MapKnowledge


@dataclass
class Placement:
    role: str  # "user" or "bot0".."botN"
    team: Team
    pos: Vec3
    look_at: Vec3 | None = None
    weapons: list[str] = field(default_factory=lambda: ["weapon_ak47"])
    hp: int = 100
    armor: int = 100
    helmet: bool = True
    profile: str | None = None  # bots only

    def angles(self) -> list[float]:
        if self.look_at is None:
            return [0.0, 0.0]
        p, y = angles_to(Vec3(self.pos.x, self.pos.y, self.pos.z + 64), self.look_at)
        return [round(p, 2), round(y, 2)]


@dataclass
class AttemptSpec:
    mode: str
    scenario: str
    zone: str
    user_team: Team
    placements: list[Placement]
    directives: dict[str, Assignment] = field(default_factory=dict)  # role -> directive
    time_limit: float = 30.0
    round_based: bool = False
    team_plans: bool = False
    cvars: list[str] = field(default_factory=list)
    plant: str | None = None  # bombsite to plant at (retake / clutch)
    notes: dict = field(default_factory=dict)

    def bots(self, team: Team | None = None) -> list[Placement]:
        return [p for p in self.placements if p.role != "user" and (team is None or p.team == team)]


@dataclass
class ModeContext:
    mk: MapKnowledge
    rng: random.Random
    profiles: list[str]
    settings: dict = field(default_factory=dict)

    # ------------------------------------------------------------- places
    def place_graph(self) -> dict[str, set[str]]:
        if hasattr(self, "_pg"):
            return self._pg  # type: ignore[attr-defined]
        g: dict[str, set[str]] = {}
        for a, nbrs in self.mk.edges.items():
            pa = self.mk.areas[a].place
            if not pa:
                continue
            for b, _ in nbrs:
                pb = self.mk.areas[b].place
                if pb and pb != pa:
                    g.setdefault(pa, set()).add(pb)
                    g.setdefault(pb, set()).add(pa)
        self._pg = g  # type: ignore[attr-defined]
        return g

    def spot(self, place: str, avoid: list[Vec3] | None = None, min_sep: float = 120.0,
             near: Vec3 | None = None) -> Vec3 | None:
        """A random standable point in ``place`` at least ``min_sep`` from ``avoid``.

        Small places (e.g. Mirage Stairs) cannot hold several players at full
        separation: the separation is relaxed down to 48 u (player hull ~32 u),
        then a neighbouring place is used."""
        sep = min_sep
        while sep >= 48.0:
            p = self._spot(place, avoid, sep, near)
            if p is not None:
                return p
            sep *= 0.6
        for nb in sorted(self.place_graph().get(place, set())):
            p = self._spot(nb, avoid, 48.0, near)
            if p is not None:
                return p
        return None

    def _spot(self, place: str, avoid: list[Vec3] | None, min_sep: float, near: Vec3 | None) -> Vec3 | None:
        areas = [a for a in self.mk.areas_in_place(place) if (a.max.x - a.min.x) >= 24 and (a.max.y - a.min.y) >= 24]
        if not areas:
            return None
        self.rng.shuffle(areas)
        if near is not None:
            areas.sort(key=lambda a: a.center.dist(near) * (0.6 + 0.8 * self.rng.random()))
        for a in areas:
            c = Vec3(self.rng.uniform(a.min.x + 12, a.max.x - 12), self.rng.uniform(a.min.y + 12, a.max.y - 12), a.center.z)
            if avoid and any(c.dist(o) < min_sep for o in avoid):
                continue
            return c
        return None

    def popular(self, side: str, k: int, exclude: set[str] | None = None) -> list[str]:
        pop = self.mk.popularity.get(side, {})
        items = [(p, w) for p, w in pop.items() if p not in (exclude or set()) and self.mk.areas_in_place(p)]
        if not items:
            items = [(p, 1.0) for p in self.mk.places() if p not in (exclude or set())]
        out = []
        pool = list(items)
        while pool and len(out) < k:
            ch = self.rng.choices(pool, weights=[w + 1e-3 for _, w in pool], k=1)[0]
            out.append(ch[0])
            pool.remove(ch)
        return out

    def site_places(self, site: str) -> list[str]:
        """Places within/next to a bombsite (from the place graph)."""
        sp = f"Bombsite{site}"
        g = self.place_graph()
        return [sp] + sorted(g.get(sp, set()))

    def profile(self) -> str | None:
        fixed = self.settings.get("profile")
        if fixed:
            return fixed
        mix = self.settings.get("profiles") or self.profiles
        return self.rng.choice(mix) if mix else None


RIFLE_T = ["weapon_ak47"]
RIFLE_CT = ["weapon_m4a1_silencer"]
KIT = ["item_assaultsuit"]


def loadout(team: Team, rng: random.Random, kind: str = "rifle") -> list[str]:
    if kind == "awp":
        main = ["weapon_awp"]
    elif kind == "pistol":
        main = ["weapon_glock" if team == Team.T else "weapon_usp_silencer"]
    elif kind == "deagle":
        main = ["weapon_deagle"]
    else:
        main = RIFLE_T if team == Team.T else rng.choice([["weapon_m4a1_silencer"], ["weapon_m4a1"]])
    side = ["weapon_glock"] if team == Team.T else ["weapon_usp_silencer"]
    return main + (side if kind != "pistol" else []) + KIT
