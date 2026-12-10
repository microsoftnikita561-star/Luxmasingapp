"""Cognitive state of a bot: reaction time, attention, fatigue, confidence.

Reaction times are sampled from an ex-Gaussian distribution (Gaussian +
exponential tail), the standard empirical shape of human simple/choice
reaction times (Luce, 1986; Ratcliff, 1993).  Parameters are per profile and
can be fitted from demos (time from first visibility to first shot,
``phantom.ml.features.reaction_times``).

Attention follows a mean-reverting Ornstein-Uhlenbeck process with slow
downward drift (vigilance decrement) that is reset by salient events
(contact, damage, round start).  Low attention lengthens reactions, widens
detection misses and increases aim error.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class ReactionParams:
    mu_s: float = 0.200  # Gaussian mean
    sigma_s: float = 0.030
    tau_s: float = 0.060  # exponential tail
    min_s: float = 0.120  # physiological floor; never faster than this
    # Extra time when the target appears in the periphery (per degree).
    eccentricity_cost_s_per_deg: float = 0.0025
    # Choice-reaction penalty when several enemies are visible (Hick's law).
    hick_b_s: float = 0.045
    # Pre-aimed / expected angle bonus (anticipation lowers RT).
    expected_bonus_s: float = 0.040


@dataclass
class CognitionParams:
    attention_mean: float = 0.85
    attention_reversion: float = 0.15  # per second
    attention_noise: float = 0.06
    vigilance_decay_per_min: float = 0.04
    decision_delay_s: float = 0.25  # time to commit to a new high-level plan
    tilt_after_death: float = 0.06
    confidence_mean: float = 0.6


class CognitiveState:
    def __init__(self, rp: ReactionParams, cp: CognitionParams, rng: random.Random):
        self.rp = rp
        self.cp = cp
        self.rng = rng
        self.attention = cp.attention_mean
        self.fatigue = 0.0
        self.confidence = cp.confidence_mean
        self._time_since_stimulus = 0.0

    # -------------------------------------------------------------- dynamics
    def step(self, dt: float) -> None:
        self._time_since_stimulus += dt
        drift = self.cp.vigilance_decay_per_min * min(1.0, self._time_since_stimulus / 60.0)
        target = self.cp.attention_mean - drift
        self.attention += self.cp.attention_reversion * (target - self.attention) * dt
        self.attention += self.cp.attention_noise * math.sqrt(dt) * self.rng.gauss(0.0, 1.0)
        self.attention = max(0.2, min(1.0, self.attention))

    def stimulus(self, strength: float = 1.0) -> None:
        """Salient event (sound, contact, damage) restores alertness."""
        self._time_since_stimulus = 0.0
        self.attention = min(1.0, self.attention + 0.25 * strength)

    def on_death(self) -> None:
        self.confidence = max(0.1, self.confidence - self.cp.tilt_after_death * 2)
        self.fatigue = min(1.0, self.fatigue + self.cp.tilt_after_death)

    def on_kill(self) -> None:
        self.confidence = min(1.0, self.confidence + 0.05)

    def on_round_start(self) -> None:
        self._time_since_stimulus = 0.0
        self.attention = max(self.attention, self.cp.attention_mean)
        self.confidence += (self.cp.confidence_mean - self.confidence) * 0.3
        self.fatigue *= 0.8

    # ------------------------------------------------------------- sampling
    def sample_reaction(self, eccentricity_deg: float, n_choices: int = 1, expected: bool = False) -> float:
        rp = self.rp
        base = self.rng.gauss(rp.mu_s, rp.sigma_s) + self.rng.expovariate(1.0 / max(1e-4, rp.tau_s))
        base += rp.eccentricity_cost_s_per_deg * max(0.0, eccentricity_deg)
        base += rp.hick_b_s * math.log2(max(1, n_choices))
        if expected:
            base -= rp.expected_bonus_s
        # Inattention slows reactions (up to +45% at attention 0.2).
        base *= 1.0 + 0.55 * (1.0 - self.attention)
        base *= 1.0 + 0.2 * self.fatigue
        return max(rp.min_s, base)

    def detection_probability(self, eccentricity_deg: float, angular_size_deg: float, exposure_s: float) -> float:
        """Probability per update that a visible target is *noticed*.

        Combines peripheral acuity fall-off with target size and the time the
        target has been exposed.  Foveal, large, long-exposed targets are
        practically always detected; tiny peripheral pixels often are not.
        """
        acuity = math.exp(-max(0.0, eccentricity_deg - 5.0) / 22.0)
        size = 1.0 - math.exp(-angular_size_deg / 0.6)
        hazard = 18.0 * acuity * size * (0.4 + 0.6 * self.attention)
        return 1.0 - math.exp(-hazard * max(0.0, exposure_s))
