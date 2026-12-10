import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT, player, world
from phantom.core.types import Team
from phantom.ml.dataset import Vocab, encode, split_by_match
from phantom.ml.models import MarkovBaseline
from phantom.ml.policy import PolicyPrior
from phantom.perception.observation import ObservationBuilder

PRE = ROOT / "models" / "pretrained" / "de_mirage"


def _samples(ids_sizes):
    rows = []
    for did, n in ids_sizes:
        for i in range(n):
            rows.append({"demo_id": did, "steamid": 1, "round": 1, "tick": i, "x": np.zeros(3), "label": 0, "cur": 0})
    return pd.DataFrame(rows)


def test_split_is_by_match_no_leakage():
    s = _samples([("a", 50), ("b", 30), ("c", 10)])
    tr, va, info = split_by_match(s)
    assert set(tr.demo_id) & set(va.demo_id) == set()
    assert info["val_demos"] == ["c"]  # smallest match held out
    tr, va, info = split_by_match(s, ["a"])
    assert set(va.demo_id) == {"a"} and "a" not in set(tr.demo_id)


def test_split_refuses_single_match():
    with pytest.raises(ValueError):
        split_by_match(_samples([("a", 10)]))


def test_pretrained_meta_is_honest():
    meta = json.loads((PRE / "meta.json").read_text(encoding="utf-8"))
    split = meta["split"]
    assert not set(split["train_demos"]) & set(split["val_demos"])
    for k in ("markov", "gru", "mlp"):
        assert k in meta["results"], k
        r = meta["results"][k]
        assert 0 <= r["top1"] <= r["top3"] <= 1


@pytest.mark.parametrize("kind", ["gru", "mlp", "markov"])
def test_policy_prior_loads_and_predicts(mirage, kind):
    pr = PolicyPrior(PRE, kind=kind, use_gpu=False)
    a = mirage.areas_in_place("TSpawn")[0]
    me = player(1, Team.T, a.center, place="TSpawn")
    mate = player(3, Team.T, a.center, place="TSpawn")
    obs = ObservationBuilder(seed=1).build(world([me, mate]), 1)
    p = None
    for _ in range(5):
        p = pr.predict(obs)
    assert p and all(0 <= v <= 1 for v in p.values())
    assert set(p) <= set(pr.vocab.places)
    assert pr.perf()["n"] >= 5 if "n" in pr.perf() else True


def test_encoder_has_no_enemy_position_inputs():
    v = Vocab.from_nav(ROOT / "maps" / "de_mirage" / "nav.json")
    s = {"side": "T", "elapsed": 10, "place": "TSpawn", "mates_places": [], "alive_us": 5, "alive_them": 5, "hp": 100,
         "weapon": "weapon_ak47", "bomb_planted": False, "x": 0, "y": 0, "vx": 0, "vy": 0, "yaw": 0}
    f1 = encode(v, s)
    s2 = dict(s, enemy_places=["BombsiteA"] * 5, enemies=[(1, 2, 3)])  # extra keys must be ignored
    assert np.array_equal(f1, encode(v, s2))


def test_markov_baseline_normalised():
    m = MarkovBaseline(4)
    m.fit(cur=np.array([1, 1, 2, 2, 3]), label=np.array([2, 2, 3, 3, 1]),
          side_t=np.array([1, 1, 0, 0, 1]), elapsed=np.array([1.0, 2, 3, 4, 5]))
    p = m.predict_proba([1], [True], [1.0])
    assert abs(p.sum() - 1) < 1e-6
