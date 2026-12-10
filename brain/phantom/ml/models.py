"""Movement-intent models: Markov baseline, MLP, GRU sequence model."""
from __future__ import annotations

import json
import math

import numpy as np

try:  # torch is only needed for training / the neural models
    import torch
    from torch import nn
except Exception:  # pragma: no cover
    torch = None
    nn = None


class MarkovBaseline:
    """P(place_{t+H} | place_t, side, time bucket) with additive smoothing.

    The simple, measurable baseline every learned model must beat.
    """

    name = "markov"

    def __init__(self, n_places: int, buckets: int = 6, alpha: float = 0.5):
        self.n = n_places
        self.buckets = buckets
        self.alpha = alpha
        self.table = np.zeros((2, buckets, n_places, n_places), dtype=np.float64)

    def _b(self, elapsed: np.ndarray) -> np.ndarray:
        return np.clip((elapsed / 115.0 * self.buckets).astype(int), 0, self.buckets - 1)

    def fit(self, cur, label, side_t, elapsed) -> None:
        b = self._b(np.asarray(elapsed))
        np.add.at(self.table, (np.asarray(side_t, dtype=int), b, np.asarray(cur), np.asarray(label)), 1.0)

    def predict_proba(self, cur, side_t, elapsed) -> np.ndarray:
        b = self._b(np.asarray(elapsed))
        rows = self.table[np.asarray(side_t, dtype=int), b, np.asarray(cur)] + self.alpha
        return rows / rows.sum(axis=1, keepdims=True)

    def to_json(self) -> dict:
        return {"type": "markov", "n": self.n, "buckets": self.buckets, "alpha": self.alpha,
                "table": self.table.tolist()}

    @staticmethod
    def from_json(d: dict) -> "MarkovBaseline":
        m = MarkovBaseline(d["n"], d["buckets"], d["alpha"])
        m.table = np.asarray(d["table"], dtype=np.float64)
        return m


if nn is not None:

    class MLPPolicy(nn.Module):
        name = "mlp"

        def __init__(self, n_in: int, n_out: int, hidden: int = 256, dropout: float = 0.1):
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(n_in, hidden), nn.ReLU(), nn.Dropout(dropout),
                nn.Linear(hidden, hidden), nn.ReLU(), nn.Dropout(dropout),
                nn.Linear(hidden, n_out),
            )

        def forward(self, x):  # x: [B, F] or [B, T, F] (uses last step)
            if x.dim() == 3:
                x = x[:, -1, :]
            return self.net(x)

    class GRUPolicy(nn.Module):
        name = "gru"

        def __init__(self, n_in: int, n_out: int, hidden: int = 128):
            super().__init__()
            self.inp = nn.Linear(n_in, hidden)
            self.gru = nn.GRU(hidden, hidden, batch_first=True)
            self.head = nn.Sequential(nn.ReLU(), nn.Linear(hidden + n_in, n_out))

        def forward(self, x):  # x: [B, T, F]
            h, _ = self.gru(torch.relu(self.inp(x)))
            return self.head(torch.cat([h[:, -1, :], x[:, -1, :]], dim=-1))


def metrics(proba: np.ndarray, y: np.ndarray) -> dict:
    eps = 1e-9
    nll = float(-np.mean(np.log(proba[np.arange(len(y)), y] + eps)))
    top1 = float((proba.argmax(1) == y).mean())
    top3 = float(np.mean([y[i] in np.argsort(-proba[i])[:3] for i in range(len(y))]))
    return {"nll": round(nll, 4), "top1": round(top1, 4), "top3": round(top3, 4), "n": int(len(y))}


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


def dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))


def entropy(p: np.ndarray) -> float:
    return float(-(p * np.log(p + 1e-12)).sum() / math.log(len(p)))
