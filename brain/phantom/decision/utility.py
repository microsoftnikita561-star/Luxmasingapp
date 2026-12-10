"""Utility-AI primitives: response curves, scored options, stochastic choice.

Choice is a softmax over utilities with a *temperature* that comes from the
difficulty level and the bot's confidence: strong bots almost always pick the
best option, weaker ones sometimes take a sub-optimal but still sensible
one.  A *commitment bonus* for the current option (hysteresis) keeps
decisions consistent instead of flickering every tick.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Callable


def linear(x: float, lo: float, hi: float) -> float:
    if hi == lo:
        return 1.0 if x >= hi else 0.0
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


def inverse(x: float, lo: float, hi: float) -> float:
    return 1.0 - linear(x, lo, hi)


def logistic(x: float, mid: float, steep: float) -> float:
    return 1.0 / (1.0 + math.exp(-steep * (x - mid)))


def bell(x: float, mid: float, width: float) -> float:
    return math.exp(-((x - mid) / max(1e-6, width)) ** 2)


@dataclass
class Option:
    name: str
    score: float
    payload: Any = None
    reasons: dict[str, float] = field(default_factory=dict)


def choose(options: list[Option], temperature: float, rng: random.Random,
           current: str | None = None, commitment: float = 0.15) -> Option:
    if not options:
        raise ValueError("no options")
    scored = []
    for o in options:
        s = o.score + (commitment if current is not None and o.name == current else 0.0)
        scored.append((o, s))
    if temperature <= 1e-3:
        return max(scored, key=lambda t: t[1])[0]
    m = max(s for _, s in scored)
    ws = [math.exp((s - m) / temperature) for _, s in scored]
    r = rng.random() * sum(ws)
    acc = 0.0
    for (o, _), w in zip(scored, ws):
        acc += w
        if r <= acc:
            return o
    return scored[-1][0]


def compose(*factors: float) -> float:
    """Multiplicative composition with the usual compensation factor
    (Dave Mark, *Behavioral Mathematics for Game AI*), so options with
    many considerations are not unfairly penalised."""
    if not factors:
        return 0.0
    n = len(factors)
    mod = 1.0 - 1.0 / n
    out = 1.0
    for f in factors:
        f = max(0.0, min(1.0, f))
        make_up = (1.0 - f) * mod
        out *= f + make_up * f
    return out


Scorer = Callable[..., Option]
