"""Difficulty levels.

Difficulty never touches game stats (HP, damage, speed, accuracy of the
weapon) — only the *quality of the bot's own decisions and motor control*:
perception, reaction, aim precision, decision temperature, coordination and
consistency.  Level names are working titles: "Faceit 10 Inspired" means
"designed to feel like", and ``calibration`` holds measured results once
they exist (see ``phantom.difficulty.adaptive`` and PROGRESS.md).  We do not
claim any ELO equivalence without measurements.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from ..profiles.profile import Profile


@dataclass(frozen=True)
class Level:
    id: str
    name_ru: str
    name_en: str
    reaction_mult: float  # x mean reaction time
    aim_noise_mult: float  # x signal-dependent noise
    fitts_mult: float  # x movement time
    detect_mult: float  # x detection hazard
    temperature: float  # decision softmax temperature
    coordination: float  # 0..1 trade/support/timing quality
    mistake_rate: float  # chance per decision to make a deliberate-ish error
    counter_strafe_mult: float
    rating: float  # internal scale for adaptive matching (not ELO)


LEVELS: dict[str, Level] = {
    lv.id: lv
    for lv in [
        Level("beginner", "Новичок", "Beginner", 1.9, 2.6, 1.6, 0.55, 0.60, 0.15, 0.20, 0.4, 600),
        Level("intermediate", "Средний", "Intermediate", 1.5, 1.9, 1.35, 0.7, 0.45, 0.35, 0.13, 0.6, 900),
        Level("advanced", "Продвинутый", "Advanced", 1.25, 1.45, 1.15, 0.85, 0.32, 0.55, 0.08, 0.75, 1200),
        Level("faceit5", "Faceit 5 (ориентир)", "Faceit Level 5 Inspired", 1.18, 1.3, 1.1, 0.9, 0.27, 0.6, 0.07, 0.8, 1350),
        Level("faceit8", "Faceit 8 (ориентир)", "Faceit Level 8 Inspired", 1.08, 1.12, 1.04, 0.96, 0.2, 0.72, 0.05, 0.88, 1600),
        Level("faceit10", "Faceit 10 (ориентир)", "Faceit Level 10 Inspired", 1.0, 1.0, 1.0, 1.0, 0.15, 0.82, 0.035, 0.93, 1800),
        Level("elo3000", "3000 ELO (ориентир)", "3000 ELO Inspired", 0.95, 0.9, 0.96, 1.05, 0.11, 0.88, 0.025, 0.96, 2000),
        Level("pro", "Профессионал (ориентир)", "Professional Inspired", 0.9, 0.8, 0.93, 1.1, 0.08, 0.93, 0.015, 0.98, 2200),
    ]
}
ADAPTIVE = "adaptive"


def apply_level(profile: Profile, level: Level) -> Profile:
    """Return a copy of ``profile`` with motor/perception scaled by ``level``."""
    p = copy.deepcopy(profile)
    p.reaction.mu_s *= level.reaction_mult
    p.reaction.tau_s *= level.reaction_mult
    p.reaction.min_s = max(0.12, p.reaction.min_s)
    p.aim.sdn_k *= level.aim_noise_mult
    p.aim.sdn_floor_deg *= level.aim_noise_mult
    p.aim.fitts_a *= level.fitts_mult
    p.aim.fitts_b *= level.fitts_mult
    p.aim.pursuit_lag_s *= level.fitts_mult
    p.style.counter_strafe = min(1.0, p.style.counter_strafe * level.counter_strafe_mult)
    return p


def interpolate(rating: float) -> Level:
    """Continuous level for adaptive difficulty: linear between neighbours."""
    ordered = sorted(LEVELS.values(), key=lambda l: l.rating)
    if rating <= ordered[0].rating:
        base = ordered[0]
        return Level("adaptive", "Адаптивный", "Adaptive", *_fields(base)[:-1], rating)
    if rating >= ordered[-1].rating:
        base = ordered[-1]
        return Level("adaptive", "Адаптивный", "Adaptive", *_fields(base)[:-1], rating)
    for lo, hi in zip(ordered, ordered[1:]):
        if lo.rating <= rating <= hi.rating:
            t = (rating - lo.rating) / (hi.rating - lo.rating)
            vals = [a + (b - a) * t for a, b in zip(_fields(lo), _fields(hi))]
            return Level("adaptive", "Адаптивный", "Adaptive", *vals[:-1], rating)
    raise AssertionError


def _fields(l: Level) -> list[float]:
    return [l.reaction_mult, l.aim_noise_mult, l.fitts_mult, l.detect_mult, l.temperature,
            l.coordination, l.mistake_rate, l.counter_strafe_mult, l.rating]
