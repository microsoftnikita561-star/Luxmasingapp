"""Small, dependency-free 3D geometry helpers in Source 2 conventions.

Source 2 / CS2 conventions used throughout the project:
  * world units are inches-like "units" (1 unit ~ 1.905 cm);
  * yaw is measured in degrees counter-clockwise from +X, in [-180, 180);
  * pitch is degrees, positive looks DOWN (as in the engine);
  * standing eye height is 64 units above the origin, crouched 46 (engine values
    from the default player view offsets).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

TICK_RATE = 64
STAND_EYE_HEIGHT = 64.0
CROUCH_EYE_HEIGHT = 46.0


@dataclass(frozen=True, slots=True)
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __add__(self, o: "Vec3") -> "Vec3":
        return Vec3(self.x + o.x, self.y + o.y, self.z + o.z)

    def __sub__(self, o: "Vec3") -> "Vec3":
        return Vec3(self.x - o.x, self.y - o.y, self.z - o.z)

    def __mul__(self, k: float) -> "Vec3":
        return Vec3(self.x * k, self.y * k, self.z * k)

    def length(self) -> float:
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)

    def length2d(self) -> float:
        return math.hypot(self.x, self.y)

    def dist(self, o: "Vec3") -> float:
        return (self - o).length()

    def dist2d(self, o: "Vec3") -> float:
        return (self - o).length2d()

    def normalized(self) -> "Vec3":
        n = self.length()
        return Vec3() if n < 1e-9 else self * (1.0 / n)

    def to_list(self) -> list[float]:
        return [round(self.x, 3), round(self.y, 3), round(self.z, 3)]

    @staticmethod
    def of(v) -> "Vec3":
        if isinstance(v, Vec3):
            return v
        if isinstance(v, dict):
            return Vec3(float(v.get("x", 0)), float(v.get("y", 0)), float(v.get("z", 0)))
        return Vec3(float(v[0]), float(v[1]), float(v[2]))


def wrap180(a: float) -> float:
    """Wrap an angle in degrees to [-180, 180)."""
    a = (a + 180.0) % 360.0 - 180.0
    return a


def angles_to(src: Vec3, dst: Vec3) -> tuple[float, float]:
    """(pitch, yaw) in engine convention that looks from src to dst."""
    d = dst - src
    yaw = math.degrees(math.atan2(d.y, d.x))
    hyp = math.hypot(d.x, d.y)
    pitch = -math.degrees(math.atan2(d.z, hyp))
    return pitch, wrap180(yaw)


def angular_distance(p1: float, y1: float, p2: float, y2: float) -> float:
    """Great-circle angle (degrees) between two view directions."""
    a = forward(p1, y1)
    b = forward(p2, y2)
    dot = max(-1.0, min(1.0, a.x * b.x + a.y * b.y + a.z * b.z))
    return math.degrees(math.acos(dot))


def forward(pitch: float, yaw: float) -> Vec3:
    cp = math.cos(math.radians(pitch))
    return Vec3(
        cp * math.cos(math.radians(yaw)),
        cp * math.sin(math.radians(yaw)),
        -math.sin(math.radians(pitch)),
    )


def angular_size(radius: float, distance: float) -> float:
    """Visual angle (degrees) subtended by a sphere of `radius` at `distance`."""
    if distance <= radius:
        return 180.0
    return math.degrees(2.0 * math.asin(radius / distance))


def segment_sphere_intersects(a: Vec3, b: Vec3, center: Vec3, radius: float) -> bool:
    """True if segment a->b passes within `radius` of center."""
    ab = b - a
    ac = center - a
    ab2 = ab.x * ab.x + ab.y * ab.y + ab.z * ab.z
    if ab2 < 1e-9:
        return a.dist(center) <= radius
    t = max(0.0, min(1.0, (ac.x * ab.x + ac.y * ab.y + ac.z * ab.z) / ab2))
    closest = a + ab * t
    return closest.dist(center) <= radius
