"""Adaptive difficulty + personal recommendations.

Rating model: Elo-style logistic between the user's rating and the bots'
effective rating.  After every attempt both are updated; the bots' rating is
then nudged so the *expected* user win rate approaches a target (default 55%,
"challenging but winnable").  The resulting bot rating is mapped to a
continuous difficulty level (``levels.interpolate``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .levels import LEVELS, Level, interpolate


def expected(user: float, bot: float) -> float:
    return 1.0 / (1.0 + 10 ** ((bot - user) / 400.0))


@dataclass
class AdaptiveState:
    user_rating: float = 1200.0
    bot_rating: float = 1200.0
    k_user: float = 32.0
    k_bot: float = 24.0
    target_win: float = 0.55
    n: int = 0

    def update(self, won: bool) -> None:
        e = expected(self.user_rating, self.bot_rating)
        s = 1.0 if won else 0.0
        k = self.k_user * (2.0 if self.n < 10 else 1.0)  # faster at the start
        self.user_rating += k * (s - e)
        # choose the bot rating whose expected user win rate equals the target
        want = self.user_rating - 400.0 * math.log10(self.target_win / (1.0 - self.target_win))
        self.bot_rating += (want - self.bot_rating) * min(1.0, self.k_bot / 100.0 * (2.0 if self.n < 10 else 1.0))
        lo = min(l.rating for l in LEVELS.values())
        hi = max(l.rating for l in LEVELS.values())
        self.bot_rating = max(lo, min(hi, self.bot_rating))
        self.n += 1

    def level(self) -> Level:
        return interpolate(self.bot_rating)

    def to_json(self) -> dict:
        return {"user_rating": self.user_rating, "bot_rating": self.bot_rating, "n": self.n, "target_win": self.target_win}

    @staticmethod
    def from_json(d: dict | None) -> "AdaptiveState":
        s = AdaptiveState()
        if d:
            s.user_rating = d.get("user_rating", s.user_rating)
            s.bot_rating = d.get("bot_rating", s.bot_rating)
            s.n = d.get("n", 0)
            s.target_win = d.get("target_win", s.target_win)
        return s


MODE_ORDER = ["duels", "prefire", "peek", "retake", "clutch", "site_defense"]


def recommend(db, limit: int = 3) -> list[dict]:
    """Next exercises from measured weaknesses (no fabricated data: an empty
    history yields a fixed onboarding sequence, labelled as such)."""
    by_mode = {r["key"]: r for r in db.by("mode")}
    by_zone = [r for r in db.by("zone") if r["key"] and r["n"] >= 3]
    recs: list[dict] = []
    if not by_mode:
        return [{"mode": m, "reason_ru": "Стартовая программа: ещё нет данных о ваших тренировках",
                 "reason_en": "Onboarding: no training data yet", "zone": ""} for m in MODE_ORDER[:limit]]
    # least practised modes first
    for m in MODE_ORDER:
        if m not in by_mode or by_mode[m]["n"] < 5:
            recs.append({"mode": m, "zone": "", "reason_ru": f"Мало попыток в режиме ({by_mode.get(m, {}).get('n', 0)})",
                         "reason_en": f"Few attempts in this mode ({by_mode.get(m, {}).get('n', 0)})"})
    # weakest zones
    for z in sorted(by_zone, key=lambda r: (r["w"] or 0) / r["n"])[:2]:
        wr = (z["w"] or 0) / z["n"]
        recs.append({"mode": "duels", "zone": z["key"], "reason_ru": f"Слабая зона: {z['key']} — {wr:.0%} побед за {z['n']} попыток",
                     "reason_en": f"Weak zone: {z['key']} — {wr:.0%} wins in {z['n']} attempts"})
    for h in db.hardest(limit=2):
        recs.append({"mode": h["mode"], "zone": h["zone"], "scenario": h["scenario"],
                     "reason_ru": f"Самый сложный сценарий: {h['scenario']} ({h['wr']:.0%})",
                     "reason_en": f"Hardest scenario: {h['scenario']} ({h['wr']:.0%})"})
    return recs[:limit]
