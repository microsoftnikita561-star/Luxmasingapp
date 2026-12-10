"""Runtime movement-intent prior (ONNX Runtime, CPU or CUDA).

Loads the active model for a map from ``models/registry.json`` (or the
shipped ``models/pretrained/<map>``) and answers "where would a human in my
situation be in 4 seconds?" from an Observation — using exactly the same
encoder as training (``dataset.encode``).
"""
from __future__ import annotations

import json
import logging
import time
from collections import deque
from pathlib import Path

import numpy as np

from ..core.types import Observation, Team
from .dataset import ROUND_TIME, Vocab, encode
from .models import MarkovBaseline, softmax

log = logging.getLogger("phantom.policy")


def resolve_model_dir(models_dir: Path, map_name: str) -> Path | None:
    reg = Path(models_dir) / "registry.json"
    if reg.exists():
        d = json.loads(reg.read_text(encoding="utf-8"))
        ver = d.get("active", {}).get(map_name)
        for v in d.get("versions", []):
            if v["version"] == ver and Path(v["path"]).exists():
                return Path(v["path"])
    pre = Path(models_dir) / "pretrained" / map_name
    return pre if (pre / "vocab.json").exists() else None


class PolicyPrior:
    def __init__(self, model_dir: Path, kind: str | None = None, use_gpu: bool = True):
        self.dir = Path(model_dir)
        meta = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        self.meta = meta
        self.vocab = Vocab.from_json(json.loads((self.dir / "vocab.json").read_text(encoding="utf-8")))
        self.kind = kind or meta.get("best_kind", "markov")
        self.seq_len = int(meta.get("seq_len", 8))
        self.sess = None
        self.markov = None
        self.latency_ms: deque[float] = deque(maxlen=500)
        self._hist: dict[int, deque] = {}
        if self.kind in ("mlp", "gru") and (self.dir / f"{self.kind}.onnx").exists():
            import onnxruntime as ort

            prov = ["CPUExecutionProvider"]
            if use_gpu and "CUDAExecutionProvider" in ort.get_available_providers():
                prov = ["CUDAExecutionProvider", "CPUExecutionProvider"]
            self.sess = ort.InferenceSession(str(self.dir / f"{self.kind}.onnx"), providers=prov)
            self.providers = self.sess.get_providers()
        else:
            self.kind = "markov"
            self.markov = MarkovBaseline.from_json(json.loads((self.dir / "markov.json").read_text(encoding="utf-8")))
            self.providers = ["numpy"]

    @property
    def version(self) -> str:
        return self.meta.get("version", self.dir.name)

    def state_from_obs(self, obs: Observation) -> dict:
        me = obs.me
        return {
            "side": "T" if me.team == Team.T else "CT",
            "elapsed": max(0.0, ROUND_TIME - obs.time_left) if not obs.bomb_planted else ROUND_TIME,
            "place": me.place,
            "mates_places": [t.place for t in obs.teammates if t.alive],
            "alive_us": obs.alive_allies, "alive_them": obs.alive_enemies,
            "hp": me.health, "weapon": me.weapon, "bomb_planted": obs.bomb_planted,
            "x": me.pos.x, "y": me.pos.y, "vx": me.vel.x, "vy": me.vel.y, "yaw": me.yaw,
        }

    def reset(self, slot: int | None = None) -> None:
        if slot is None:
            self._hist.clear()
        else:
            self._hist.pop(slot, None)

    def predict(self, obs: Observation) -> dict[str, float]:
        t0 = time.perf_counter()
        s = self.state_from_obs(obs)
        f = encode(self.vocab, s)
        h = self._hist.setdefault(obs.me.slot, deque(maxlen=self.seq_len))
        h.append(f)
        if self.sess is not None:
            if self.kind == "gru":
                x = np.zeros((1, self.seq_len, len(f)), dtype=np.float32)
                arr = np.stack(h)
                x[0, self.seq_len - len(arr):] = arr
            else:
                x = f[None, :]
            p = softmax(self.sess.run(None, {"x": x})[0])[0]
        else:
            p = self.markov.predict_proba([self.vocab.index(s["place"])], [s["side"] == "T"], [s["elapsed"]])[0]
        self.latency_ms.append((time.perf_counter() - t0) * 1000.0)
        return {self.vocab.places[i]: float(p[i]) for i in np.argsort(-p)[:8] if self.vocab.places[i]}

    def perf(self) -> dict:
        a = sorted(self.latency_ms)
        if not a:
            return {"n": 0}
        return {"n": len(a), "p50_ms": round(a[len(a) // 2], 3), "p95_ms": round(a[int(len(a) * 0.95) - 1], 3),
                "providers": self.providers, "kind": self.kind, "version": self.version}
