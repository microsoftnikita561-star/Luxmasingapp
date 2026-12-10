"""Map knowledge built ONLY from real game data.

Sources, in order of preference (no hand-typed coordinates anywhere):

1. ``nav.json`` exported in-game by the plugin command ``phantom_export_map``
   (``CCSNavArea.GetAllNavAreas`` + spawn entities + ``func_bomb_target``
   bounds), or converted from awpy's nav mesh files (``phantom maps import-awpy``).
2. Place names: from awpy nav (areas carry place names) or, if missing,
   assigned by majority vote of ``last_place_name`` samples in parsed demos
   (``phantom maps label-from-demos``).
3. Popularity / route statistics: mined from demos
   (``phantom.ml.positions``) and stored in ``stats.json``.

The graph is built from area geometry: two areas are linked when their 2D
rectangles touch and the height step is walkable (or a drop).
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from ..core.geometry import Vec3

STEP_HEIGHT = 18.0  # CS2 sv_stepsize default
JUMP_HEIGHT = 56.0  # crouch-jump clearance, approx. engine value
MAX_DROP = 260.0


@dataclass
class NavArea:
    id: int
    min: Vec3
    max: Vec3
    place: str = ""
    center: Vec3 = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.center = Vec3((self.min.x + self.max.x) / 2, (self.min.y + self.max.y) / 2, (self.min.z + self.max.z) / 2)

    def contains2d(self, p: Vec3, pad: float = 0.0) -> bool:
        return self.min.x - pad <= p.x <= self.max.x + pad and self.min.y - pad <= p.y <= self.max.y + pad

    @property
    def area2d(self) -> float:
        return max(1.0, (self.max.x - self.min.x) * (self.max.y - self.min.y))


@dataclass
class MapKnowledge:
    map_name: str
    areas: dict[int, NavArea]
    spawns_t: list[Vec3] = field(default_factory=list)
    spawns_ct: list[Vec3] = field(default_factory=list)
    bombsites: dict[str, tuple[Vec3, Vec3]] = field(default_factory=dict)  # name -> (min, max)
    source: str = ""
    popularity: dict[str, dict[str, float]] = field(default_factory=dict)  # side -> place -> weight
    edges: dict[int, list[tuple[int, float]]] = field(default_factory=dict)
    _grid: dict[tuple[int, int], list[int]] = field(default_factory=dict)
    GRID = 256.0

    # ------------------------------------------------------------- loading
    @staticmethod
    def load(path: Path) -> "MapKnowledge":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        areas = {
            int(a["id"]): NavArea(int(a["id"]), Vec3.of(a["min"]), Vec3.of(a["max"]), str(a.get("place", "")))
            for a in d["areas"]
        }
        mk = MapKnowledge(
            map_name=d["map"],
            areas=areas,
            spawns_t=[Vec3.of(p) for p in d.get("spawns_t", [])],
            spawns_ct=[Vec3.of(p) for p in d.get("spawns_ct", [])],
            bombsites={k: (Vec3.of(v[0]), Vec3.of(v[1])) for k, v in d.get("bombsites", {}).items()},
            source=d.get("source", ""),
        )
        stats = Path(path).with_name("stats.json")
        if stats.exists():
            mk.popularity = json.loads(stats.read_text(encoding="utf-8")).get("place_popularity", {})
        mk.build_graph(d.get("connections"))
        return mk

    def save(self, path: Path) -> None:
        d = {
            "map": self.map_name,
            "source": self.source,
            "areas": [
                {"id": a.id, "min": a.min.to_list(), "max": a.max.to_list(), "place": a.place} for a in self.areas.values()
            ],
            "spawns_t": [p.to_list() for p in self.spawns_t],
            "spawns_ct": [p.to_list() for p in self.spawns_ct],
            "bombsites": {k: [v[0].to_list(), v[1].to_list()] for k, v in self.bombsites.items()},
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(d), encoding="utf-8")

    # --------------------------------------------------------------- graph
    def _index(self) -> None:
        self._grid.clear()
        for a in self.areas.values():
            for gx in range(int(math.floor(a.min.x / self.GRID)), int(math.floor(a.max.x / self.GRID)) + 1):
                for gy in range(int(math.floor(a.min.y / self.GRID)), int(math.floor(a.max.y / self.GRID)) + 1):
                    self._grid.setdefault((gx, gy), []).append(a.id)

    def build_graph(self, connections: list | None = None) -> None:
        self._index()
        self.edges = {i: [] for i in self.areas}
        if connections:  # explicit connectivity from the nav file
            for src, dst in connections:
                if src in self.areas and dst in self.areas:
                    self.edges[src].append((dst, self.areas[src].center.dist(self.areas[dst].center)))
            return
        eps = 2.0
        for a in self.areas.values():
            cand = set()
            for gx in range(int(math.floor((a.min.x - eps) / self.GRID)), int(math.floor((a.max.x + eps) / self.GRID)) + 1):
                for gy in range(int(math.floor((a.min.y - eps) / self.GRID)), int(math.floor((a.max.y + eps) / self.GRID)) + 1):
                    cand.update(self._grid.get((gx, gy), ()))
            for bid in cand:
                if bid == a.id:
                    continue
                b = self.areas[bid]
                overlap_x = min(a.max.x, b.max.x) - max(a.min.x, b.min.x)
                overlap_y = min(a.max.y, b.max.y) - max(a.min.y, b.min.y)
                touching = (overlap_x >= -eps and overlap_y > 4.0) or (overlap_y >= -eps and overlap_x > 4.0)
                if not touching:
                    continue
                dz = b.center.z - a.center.z
                if dz <= JUMP_HEIGHT and dz >= -MAX_DROP:
                    cost = a.center.dist(b.center) * (1.6 if dz > STEP_HEIGHT else 1.0)
                    self.edges[a.id].append((bid, cost))

    # ------------------------------------------------------------- queries
    def area_at(self, p: Vec3, strict: bool = False) -> NavArea | None:
        """Nav area under ``p`` (closest in height).  If none contains the
        point and ``strict`` is False, the nearest area centre in the
        surrounding grid rings is returned."""
        gx, gy = int(math.floor(p.x / self.GRID)), int(math.floor(p.y / self.GRID))
        best, best_d = None, 1e18
        for aid in self._grid.get((gx, gy), ()):
            a = self.areas[aid]
            if a.min.x - 1.0 <= p.x <= a.max.x + 1.0 and a.min.y - 1.0 <= p.y <= a.max.y + 1.0:
                dz = abs(p.z - a.center.z)
                if dz < best_d:
                    best, best_d = a, dz
        if best is not None or strict:
            return best
        for ring in range(0, 8):
            for ix in range(gx - ring, gx + ring + 1):
                for iy in range(gy - ring, gy + ring + 1):
                    if max(abs(ix - gx), abs(iy - gy)) != ring:
                        continue
                    for aid in self._grid.get((ix, iy), ()):
                        a = self.areas[aid]
                        c = a.center
                        d = (c.x - p.x) ** 2 + (c.y - p.y) ** 2 + 4 * (c.z - p.z) ** 2
                        if d < best_d:
                            best, best_d = a, d
            if best is not None and ring >= 1:
                return best
        return best

    def place_of(self, p: Vec3) -> str:
        a = self.area_at(p)
        return a.place if a else ""

    def areas_in_place(self, place: str) -> list[NavArea]:
        return [a for a in self.areas.values() if a.place == place]

    def places(self) -> list[str]:
        return sorted({a.place for a in self.areas.values() if a.place})

    def path(self, start: Vec3, goal: Vec3) -> list[Vec3]:
        sa, ga = self.area_at(start), self.area_at(goal)
        if sa is None or ga is None:
            return [goal]
        if sa.id == ga.id:
            return [goal]
        open_ = [(0.0, sa.id)]
        g = {sa.id: 0.0}
        came: dict[int, int] = {}
        gc = ga.center
        while open_:
            _, cur = heapq.heappop(open_)
            if cur == ga.id:
                break
            for nb, c in self.edges.get(cur, ()):
                ng = g[cur] + c
                if ng < g.get(nb, 1e18):
                    g[nb] = ng
                    came[nb] = cur
                    heapq.heappush(open_, (ng + self.areas[nb].center.dist(gc), nb))
        if ga.id not in came:
            return [goal]
        seq = [ga.id]
        while seq[-1] != sa.id:
            seq.append(came[seq[-1]])
        seq.reverse()
        pts = [self.areas[i].center for i in seq[1:-1]]
        return pts + [goal]

    def path_length(self, start: Vec3, goal: Vec3) -> float:
        pts = [start] + self.path(start, goal)
        return sum(pts[i].dist(pts[i + 1]) for i in range(len(pts) - 1))

    def place_weight(self, side: str, place: str) -> float:
        return self.popularity.get(side, {}).get(place, 0.0)

    def in_bombsite(self, p: Vec3) -> str:
        for name, (mn, mx) in self.bombsites.items():
            if mn.x <= p.x <= mx.x and mn.y <= p.y <= mx.y and mn.z - 64 <= p.z <= mx.z + 64:
                return name
        return ""

    def bombsite_center(self, name: str) -> Vec3 | None:
        if name not in self.bombsites:
            return None
        mn, mx = self.bombsites[name]
        return Vec3((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z)


class MapRegistry:
    """Loads ``maps/<map>/config.json`` + ``nav.json`` lazily."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._cache: dict[str, MapKnowledge] = {}

    def configs(self) -> list[dict]:
        out = []
        for f in sorted(self.root.glob("*/config.json")):
            cfg = json.loads(f.read_text(encoding="utf-8"))
            cfg["has_nav"] = (f.parent / "nav.json").exists()
            cfg["has_stats"] = (f.parent / "stats.json").exists()
            out.append(cfg)
        return out

    def config(self, name: str) -> dict:
        return json.loads((self.root / name / "config.json").read_text(encoding="utf-8"))

    def knowledge(self, name: str) -> MapKnowledge | None:
        if name in self._cache:
            return self._cache[name]
        f = self.root / name / "nav.json"
        if not f.exists():
            return None
        mk = MapKnowledge.load(f)
        self._cache[name] = mk
        return mk

    def invalidate(self, name: str) -> None:
        self._cache.pop(name, None)
