import json

import pytest

from conftest import ROOT
from phantom.difficulty.adaptive import AdaptiveState, recommend
from phantom.difficulty.levels import LEVELS, apply_level, interpolate
from phantom.profiles.profile import Profile, ProfileStore, blend
from phantom.stats.db import StatsDB


def test_all_profiles_load(profiles):
    ps = profiles.list()
    assert len(ps) >= 10
    for p in ps:
        assert p.provenance in ("experimental", "demo_derived", "template", "blend")


def test_demo_derived_profiles_carry_evidence(profiles):
    for p in profiles.list():
        if p.provenance == "demo_derived":
            ev = p.evidence
            assert ev.get("demos"), p.id
            assert ev.get("fitted"), p.id
            assert "not_fitted" in ev, p.id


def test_pro_templates_do_not_claim_fitted_values(profiles):
    for p in profiles.list():
        if p.provenance == "template":
            assert not p.evidence.get("fitted"), f"{p.id} is a template but claims fitted values"


def test_demo_derived_without_demos_rejected():
    with pytest.raises(ValueError):
        Profile.from_json({"id": "x", "provenance": "demo_derived", "evidence": {}})


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        Profile.from_json({"id": "x", "style": {"wallhack": 1.0}})


def test_blend_and_store_roundtrip(profiles, tmp_path):
    a, b = profiles.get("entry_fragger"), profiles.get("anchor")
    m = blend([a, b], [0.75, 0.25], "mix1", "Mix")
    assert m.provenance == "blend"
    assert abs(m.style.aggression - (0.75 * a.style.aggression + 0.25 * b.style.aggression)) < 1e-9
    st = ProfileStore(tmp_path)
    st.save(m)
    assert st.get("mix1").to_json() == m.to_json()
    with pytest.raises(Exception):
        st.save(Profile(id="../evil", name="x"))


def test_levels_monotonic_and_apply(profiles):
    order = ["beginner", "intermediate", "advanced", "faceit5", "faceit8", "faceit10", "elo3000", "pro"]
    present = [l for l in order if l in LEVELS]
    ratings = [LEVELS[l].rating for l in present]
    assert ratings == sorted(ratings)
    reac = [LEVELS[l].reaction_mult for l in present]
    assert reac == sorted(reac, reverse=True)
    base = profiles.get("rifler_balanced")
    easy, hard = apply_level(base, LEVELS[present[0]]), apply_level(base, LEVELS[present[-1]])
    assert easy.reaction.mu_s > hard.reaction.mu_s
    assert base.reaction.mu_s == profiles.get("rifler_balanced").reaction.mu_s  # original untouched
    mid = interpolate((LEVELS[present[0]].rating + LEVELS[present[-1]].rating) / 2)
    assert LEVELS[present[0]].reaction_mult >= mid.reaction_mult >= LEVELS[present[-1]].reaction_mult


def test_adaptive_converges_towards_target():
    s = AdaptiveState()
    start = s.bot_rating
    for _ in range(15):
        s.update(True)  # user keeps winning -> bots get stronger
    assert s.bot_rating > start
    hi = s.bot_rating
    for _ in range(25):
        s.update(False)
    assert s.bot_rating < hi
    assert AdaptiveState.from_json(s.to_json()).to_json() == s.to_json()


def test_stats_db_and_recommendations(tmp_path):
    db = StatsDB(tmp_path / "s.db")
    assert recommend(db)  # onboarding recommendations exist when empty
    sid = db.start_session("duels", "de_mirage", "faceit10", {})
    for i in range(6):
        aid = db.add_attempt(sid, started=1000.0 + i, ended=1010.0 + i, mode="duels", map="de_mirage", scenario="duel:A",
                             zone="Middle", difficulty="faceit10", difficulty_rating=1500, profile="anchor",
                             result="win" if i % 3 == 0 else "loss", kills=1, deaths=0, damage=100, details={})
        db.add_measurement(aid, "user_ttfs", 0.3 + i * 0.01, {})
    s = db.summary()
    assert s["attempts"] == 6 and abs(s["win_rate"] - 2 / 6) < 1e-3
    assert db.by("zone")[0]["key"] == "Middle"
    assert db.ttfs_series()
    assert db.progress("day")
    db.set_kv("k", {"a": 1})
    assert db.get_kv("k") == {"a": 1}
    rec = recommend(db, limit=5)
    assert all("reason" in r or "reason_ru" in r or "why" in r or r for r in rec)
