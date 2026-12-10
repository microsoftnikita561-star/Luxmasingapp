"""Human-like aiming.

Instead of "perfect aim + random noise" this implements the motor-control
models that describe how humans actually move a pointer:

* **Stochastic optimized-submovement model** (Meyer et al., 1988): a fast
  aimed movement is a *primary submovement* that covers most of the distance,
  followed by one or more smaller *corrective submovements*.
* **Signal-dependent noise** (Harris & Wolpert, 1998): endpoint error of each
  submovement has a standard deviation proportional to its amplitude, so long
  flicks miss by more than small adjustments.
* **Minimum-jerk velocity profile** (Flash & Hogan, 1985) for each
  submovement: smooth bell-shaped angular velocity, natural acceleration and
  deceleration of the camera.
* **Fitts' law** for submovement duration: MT = a + b * log2(1 + A / W).
* **Smooth pursuit with lag** for tracking moving targets: the aim follows a
  delayed, low-pass-filtered estimate of the target, so it trails strafing
  targets the way people do.
* **Micro-corrections / tremor**: a low-amplitude, band-limited (~8-12 Hz
  physiological tremor) component instead of white noise.

All parameters live in ``AimParams`` and are per-bot (profile + difficulty),
and can be fitted from demos (``phantom.ml.features``).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from ..core.geometry import wrap180


@dataclass
class AimParams:
    # Fitts' law coefficients (seconds) in angle space.
    fitts_a: float = 0.045
    fitts_b: float = 0.055
    target_width_deg: float = 1.2  # effective angular target width (head-ish)
    # Fraction of the distance a primary submovement aims to cover
    # (people deliberately undershoot slightly).
    primary_gain: float = 0.94
    # Signal-dependent noise: endpoint SD = k * amplitude (+ floor).
    sdn_k: float = 0.075
    sdn_floor_deg: float = 0.12
    # Corrective submovements stop when error is below this.
    settle_deg: float = 0.35
    max_corrections: int = 3
    # Pause between submovements (visual feedback loop), seconds.
    inter_submovement_s: float = 0.035
    # Tracking.
    pursuit_lag_s: float = 0.09
    pursuit_gain: float = 0.85
    # Tremor amplitude (deg) at ~10 Hz.
    tremor_deg: float = 0.04
    # Preferred vertical "crosshair placement" error (deg) when idle.
    placement_pitch_bias: float = 0.0


@dataclass
class _Submove:
    start_p: float
    start_y: float
    end_p: float
    end_y: float
    duration: float
    t: float = 0.0


class AimController:
    """Turns a desired look target into smooth per-update view angles."""

    def __init__(self, params: AimParams, rng: random.Random | None = None):
        self.p = params
        self.rng = rng or random.Random()
        self.pitch = 0.0
        self.yaw = 0.0
        self._move: _Submove | None = None
        self._pause = 0.0
        self._corrections = 0
        self._goal: tuple[float, float] | None = None
        self._tremor_phase = self.rng.random() * math.tau
        self._pursuit_p = 0.0
        self._pursuit_y = 0.0
        self._fatigue = 0.0  # 0..1, from humanize.state

    def sync(self, pitch: float, yaw: float) -> None:
        """Re-anchor to the real in-game view angles."""
        self.pitch, self.yaw = pitch, yaw

    def set_fatigue(self, f: float) -> None:
        self._fatigue = max(0.0, min(1.0, f))

    # -------------------------------------------------------------- planning
    def _fitts_time(self, amplitude: float) -> float:
        w = self.p.target_width_deg
        return self.p.fitts_a + self.p.fitts_b * math.log2(1.0 + amplitude / w)

    def _plan(self, goal_p: float, goal_y: float, primary: bool) -> None:
        dp = goal_p - self.pitch
        dy = wrap180(goal_y - self.yaw)
        amp = math.hypot(dp, dy)
        gain = self.p.primary_gain if primary else 1.0
        sd = (self.p.sdn_k * (1.0 + 0.6 * self._fatigue)) * amp + self.p.sdn_floor_deg
        # Error is anisotropic: larger along the movement direction.
        if amp > 1e-6:
            ux, uy = dy / amp, dp / amp
        else:
            ux, uy = 1.0, 0.0
        along = self.rng.gauss(0.0, sd)
        across = self.rng.gauss(0.0, sd * 0.5)
        end_y = self.yaw + dy * gain + ux * along - uy * across
        end_p = self.pitch + dp * gain + uy * along + ux * across
        dur = self._fitts_time(amp) * (1.0 + 0.25 * self._fatigue)
        self._move = _Submove(self.pitch, self.yaw, max(-89.0, min(89.0, end_p)), end_y, max(0.02, dur))

    def look_at(self, goal_pitch: float, goal_yaw: float, flick: bool = True) -> None:
        """Set a new aim goal. ``flick`` = ballistic acquisition of a new target."""
        if self._goal is not None and flick:
            # Same goal (within settle) -> keep current plan.
            if abs(self._goal[0] - goal_pitch) < 0.5 and abs(wrap180(self._goal[1] - goal_yaw)) < 0.5:
                return
        self._goal = (goal_pitch, goal_yaw)
        self._corrections = 0
        self._pause = 0.0
        if flick:
            self._plan(goal_pitch, goal_yaw, primary=True)
        else:
            self._move = None

    def track(self, goal_pitch: float, goal_yaw: float, dt: float) -> None:
        """Continuous smooth-pursuit tracking (target already acquired)."""
        a = 1.0 - math.exp(-dt / max(1e-3, self.p.pursuit_lag_s))
        self._pursuit_p += (goal_pitch - self._pursuit_p) * a
        self._pursuit_y += wrap180(goal_yaw - self._pursuit_y) * a
        self._goal = (goal_pitch, goal_yaw)
        if self._move is None:
            self.pitch += (self._pursuit_p - self.pitch) * self.p.pursuit_gain * a * 4.0
            self.yaw += wrap180(self._pursuit_y - self.yaw) * self.p.pursuit_gain * a * 4.0

    def error_to_goal(self) -> float:
        if self._goal is None:
            return 0.0
        return math.hypot(self._goal[0] - self.pitch, wrap180(self._goal[1] - self.yaw))

    def is_settled(self) -> bool:
        return self._move is None and self.error_to_goal() <= self.p.settle_deg * 2.5

    # ---------------------------------------------------------------- update
    def update(self, dt: float) -> tuple[float, float]:
        if self._move is not None:
            m = self._move
            m.t += dt
            s = min(1.0, m.t / m.duration)
            # Minimum-jerk position profile.
            k = 10 * s**3 - 15 * s**4 + 6 * s**5
            self.pitch = m.start_p + (m.end_p - m.start_p) * k
            self.yaw = m.start_y + wrap180(m.end_y - m.start_y) * k
            if s >= 1.0:
                self._move = None
                self._pause = self.p.inter_submovement_s * (0.7 + 0.6 * self.rng.random())
                self._pursuit_p, self._pursuit_y = self.pitch, self.yaw
        elif self._goal is not None:
            if self._pause > 0:
                self._pause -= dt
            elif self.error_to_goal() > self.p.settle_deg and self._corrections < self.p.max_corrections:
                self._corrections += 1
                self._plan(self._goal[0], self._goal[1], primary=False)
        # Physiological tremor (band-limited, ~10 Hz), scaled by fatigue.
        self._tremor_phase += dt * math.tau * (9.0 + 2.0 * self.rng.random())
        tr = self.p.tremor_deg * (1.0 + self._fatigue)
        tp = tr * math.sin(self._tremor_phase)
        ty = tr * math.cos(self._tremor_phase * 0.83)
        self.yaw = wrap180(self.yaw)
        self.pitch = max(-89.0, min(89.0, self.pitch))
        return self.pitch + tp, wrap180(self.yaw + ty)
