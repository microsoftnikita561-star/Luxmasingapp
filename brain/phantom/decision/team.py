"""Team-level strategy: one decision per round, then individual autonomy.

Plans are generated from map *data* (nav graph, place names, bombsites,
demo-mined popularity), not from hard-coded callout lists, so the same code
works on every map whose nav was imported.

T side: execute A/B, split A/B (two routes), default-then-late-execute, rush,
fake.  CT side: standard (spread by popularity), stack A/B, aggressive.
Choice is utility based (economy, score, round time habit, profile tempo,
opponent model) with difficulty-dependent temperature.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..core.geometry import Vec3
from ..core.types import Team
from ..maps.knowledge import MapKnowledge
from .utility import Option, choose, compose, linear


@dataclass
class Assignment:
    slot: int
    role: str  # entry|support|lurk|anchor|rotator|awp|aggressor
    waypoints: list[str]  # place names to go through, in order
    final_place: str
    final_pos: Vec3 | None
    hold_place: str  # where to look when holding
    go_time: float  # round time_left at which to start the execute leg
    # Recorded route (seconds since round start, position) for demo replay.
    # The bot follows it while the situation matches the recording and
    # switches to autonomous decisions as soon as it diverges.
    route: list[tuple[float, Vec3]] | None = None
    hold_pos_look: Vec3 | None = None  # explicit point to aim at while holding (scenario modes)
    start_delay: float = 0.0  # seconds after round start before leaving the start position


@dataclass
class TeamPlan:
    team: Team
    name: str
    target_site: str
    assignments: dict[int, Assignment] = field(default_factory=dict)
    reasons: dict[str, float] = field(default_factory=dict)


def place_route(mk: MapKnowledge, start: Vec3, goal: Vec3, penalty_areas: set[int] | None = None) -> tuple[list[str], set[int]]:
    """Ordered list of distinct place names along the nav path start->goal."""
    pts = mk.path(start, goal)
    names: list[str] = []
    used: set[int] = set()
    for p in pts:
        a = mk.area_at(p)
        if a is None:
            continue
        used.add(a.id)
        if a.place and (not names or names[-1] != a.place):
            names.append(a.place)
    return names, used


def alt_route(mk: MapKnowledge, start: Vec3, goal: Vec3, avoid_places: set[str]) -> list[str]:
    """Second, different route: temporarily remove edges into avoided places."""
    saved = mk.edges
    mk.edges = {
        a: [(b, c * (8.0 if mk.areas[b].place in avoid_places else 1.0)) for b, c in nbrs]
        for a, nbrs in saved.items()
    }
    try:
        names, _ = place_route(mk, start, goal)
    finally:
        mk.edges = saved
    return names


def pick_pos_in_place(mk: MapKnowledge, place: str, rng: random.Random, near: Vec3 | None = None) -> Vec3 | None:
    areas = mk.areas_in_place(place)
    if not areas:
        return None
    weights = [a.area2d ** 0.5 for a in areas]
    if near is not None:
        weights = [w / (1.0 + a.center.dist(near) / 600.0) for w, a in zip(weights, areas)]
    a = rng.choices(areas, weights=weights, k=1)[0]
    return a.center


class TeamStrategist:
    def __init__(self, team: Team, rng: random.Random, temperature: float = 0.2, coordination: float = 0.7):
        self.team = team
        self.rng = rng
        self.temperature = temperature
        self.coordination = coordination
        self.history: list[str] = []
        self.plan: TeamPlan | None = None

    def new_round(self, mk: MapKnowledge, members: dict[int, tuple[Vec3, dict]], econ: float,
                  score_diff: int, round_time: float, opponent_top: list[tuple[str, float]] | None = None) -> TeamPlan:
        """members: slot -> (position, style dict: aggression/tempo/lurk/awp_preference)."""
        sites = [s for s in mk.bombsites]
        if not sites:
            raise RuntimeError(f"{mk.map_name}: no bombsites in nav data")
        if self.team == Team.T:
            plan = self._t_plan(mk, members, econ, score_diff, round_time, sites)
        else:
            plan = self._ct_plan(mk, members, sites, opponent_top or [])
        self.plan = plan
        self.history.append(plan.name)
        return plan

    # ------------------------------------------------------------------ T
    def _t_plan(self, mk, members, econ, score_diff, round_time, sites) -> TeamPlan:
        tempo = sum(s.get("tempo", 0.5) for _, s in members.values()) / max(1, len(members))
        options: list[Option] = []
        recent = self.history[-3:]
        for site in sites:
            for kind in ("execute", "split", "default", "rush"):
                name = f"{kind}_{site}"
                rep = recent.count(name)
                novelty = 1.0 - 0.3 * rep  # avoid mechanical repetition
                if kind == "execute":
                    s = compose(0.75, linear(econ, 0.2, 0.8) * 0.6 + 0.4, novelty)
                elif kind == "split":
                    s = compose(0.65 * self.coordination + 0.2, linear(econ, 0.3, 0.9) * 0.5 + 0.5, novelty)
                elif kind == "default":
                    s = compose(0.7, 1.0 - 0.5 * tempo, novelty)
                else:  # rush
                    s = compose(0.35 + 0.4 * tempo, 1.0 - 0.4 * linear(econ, 0.6, 1.0), novelty)
                options.append(Option(name, s, (kind, site)))
        opt = choose(options, self.temperature, self.rng)
        kind, site = opt.payload
        plan = TeamPlan(Team.T, opt.name, site, reasons={o.name: round(o.score, 3) for o in options})
        goal = mk.bombsite_center(site)
        starts = {s: p for s, (p, _) in members.items()}
        centroid = Vec3(sum(p.x for p in starts.values()) / len(starts), sum(p.y for p in starts.values()) / len(starts),
                        sum(p.z for p in starts.values()) / len(starts))
        main_route, _ = place_route(mk, centroid, goal)
        second = alt_route(mk, centroid, goal, set(main_route[1:-1])) if kind == "split" else main_route
        slots = sorted(members, key=lambda s: -members[s][1].get("aggression", 0.5))
        lurker = max(members, key=lambda s: members[s][1].get("lurk", 0.0)) if len(members) >= 4 else None
        go = {"execute": round_time - 25 - 10 * (1 - tempo), "split": round_time - 35,
              "default": 40 + 20 * (1 - tempo), "rush": round_time}[kind]
        go = max(10.0, go + self.rng.uniform(-6, 6))
        other_site = next((s for s in sites if s != site), site)
        for i, slot in enumerate(slots):
            if kind == "split" and i % 2 == 1:
                route = second
            else:
                route = main_route
            role = "entry" if i == 0 else "support"
            if slot == lurker and kind in ("execute", "default", "split"):
                lr, _ = place_route(mk, starts[slot], mk.bombsite_center(other_site))
                mid = lr[len(lr) // 2] if lr else ""
                plan.assignments[slot] = Assignment(slot, "lurk", lr[: len(lr) // 2 + 1], mid,
                                                    pick_pos_in_place(mk, mid, self.rng), mid, go)
                continue
            final = route[-1] if route else ""
            plan.assignments[slot] = Assignment(
                slot, role, route, final, pick_pos_in_place(mk, final, self.rng, goal) if final else goal,
                final, go if kind != "default" else go - i * 2.0,
            )
        return plan

    # ----------------------------------------------------------------- CT
    def _ct_plan(self, mk, members, sites, opponent_top) -> TeamPlan:
        options = [Option("standard", 0.7)]
        threat_site = {}
        for place, cnt in opponent_top:
            for s in sites:
                c = mk.bombsite_center(s)
                areas = mk.areas_in_place(place)
                if c and areas:
                    d = min(a.center.dist(c) for a in areas)
                    threat_site[s] = threat_site.get(s, 0.0) + cnt / (1.0 + d / 800.0)
        for s in sites:
            options.append(Option(f"stack_{s}", 0.35 + 0.4 * min(1.0, threat_site.get(s, 0.0) / 5.0)))
        options.append(Option("aggressive", 0.3 + 0.3 * (sum(m[1].get("aggression", 0.5) for m in members.values()) / max(1, len(members)))))
        opt = choose(options, self.temperature, self.rng, self.history[-1] if self.history else None, 0.05)
        plan = TeamPlan(Team.CT, opt.name, opt.name.split("_")[-1] if opt.name.startswith("stack") else "",
                        reasons={o.name: round(o.score, 3) for o in options})
        # candidate positions per site: the site place + places on T's approach routes
        cand: dict[str, list[str]] = {}
        spawn_t = mk.spawns_t[0] if mk.spawns_t else None
        for s in sites:
            c = mk.bombsite_center(s)
            route, _ = place_route(mk, spawn_t, c) if spawn_t else ([], set())
            near = [p for p in route[-3:] if p]
            cand[s] = list(dict.fromkeys(near + [f"Bombsite{s}"]))
        n = len(members)
        if opt.name.startswith("stack"):
            site = opt.name.split("_")[1]
            per = {site: max(1, n - 1)}
            for s in sites:
                if s != site:
                    per[s] = n - per[site]
        else:
            per = {s: n // len(sites) for s in sites}
            for k in range(n - sum(per.values())):
                per[sites[k % len(sites)]] += 1
        slots = list(members)
        self.rng.shuffle(slots)
        idx = 0
        for s, k in per.items():
            places = cand.get(s) or [f"Bombsite{s}"]
            ranked = sorted(places, key=lambda p: -(mk.place_weight("CT", p) + self.rng.random() * 0.3))
            for j in range(k):
                if idx >= len(slots):
                    break
                slot = slots[idx]
                idx += 1
                place = ranked[j % len(ranked)]
                aggressive = opt.name == "aggressive" and j == 0
                hold_route = cand.get(s, [])
                hold = hold_route[0] if hold_route and hold_route[0] != place else place
                plan.assignments[slot] = Assignment(
                    slot, "aggressor" if aggressive else ("anchor" if j == 0 else "rotator"),
                    [place], place, pick_pos_in_place(mk, place, self.rng), hold, 999.0,
                )
        return plan
