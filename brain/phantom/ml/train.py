"""Training, checkpoints/resume, evaluation, ONNX export and model registry."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np

from .models import MarkovBaseline, metrics, softmax

log = logging.getLogger("phantom.ml.train")


class Progress:
    """Writes real progress to a JSON file the dashboard polls."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self.state: dict = {"stage": "idle", "started": time.time(), "log": []}

    def update(self, **kw) -> None:
        self.state.update(kw)
        self.state["updated"] = time.time()
        if "message" in kw:
            self.state["log"] = (self.state["log"] + [f"{time.strftime('%H:%M:%S')} {kw['message']}"])[-200:]
            log.info(kw["message"])
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)


def device():
    import torch

    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def train_neural(kind: str, Xtr, ytr, Xva, yva, n_out: int, ckpt_dir: Path, progress: Progress,
                 epochs: int = 30, batch: int = 512, lr: float = 2e-3, resume: bool = True, seed: int = 0) -> tuple[object, dict]:
    import torch
    from torch import nn

    from .models import GRUPolicy, MLPPolicy

    torch.manual_seed(seed)
    dev = device()
    n_in = Xtr.shape[-1]
    model = (MLPPolicy(n_in, n_out) if kind == "mlp" else GRUPolicy(n_in, n_out)).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ck = ckpt_dir / f"{kind}_last.pt"
    start, best, best_state, history = 0, float("inf"), None, []
    if resume and ck.exists():
        s = torch.load(ck, map_location=dev, weights_only=False)
        if s.get("n_in") == n_in and s.get("n_out") == n_out:
            model.load_state_dict(s["model"])
            opt.load_state_dict(s["opt"])
            start, best, history = s["epoch"] + 1, s["best"], s["history"]
            best_state = s.get("best_state")
            progress.update(message=f"{kind}: resumed from epoch {start}")
    Xt = torch.tensor(Xtr, device=dev)
    yt = torch.tensor(ytr, dtype=torch.long, device=dev)
    Xv = torch.tensor(Xva, device=dev)
    yv = torch.tensor(yva, dtype=torch.long, device=dev)
    lossf = nn.CrossEntropyLoss()
    patience, bad = 6, 0
    for ep in range(start, epochs):
        model.train()
        perm = torch.randperm(len(Xt), device=dev)
        tot = 0.0
        for i in range(0, len(perm), batch):
            idx = perm[i:i + batch]
            opt.zero_grad()
            loss = lossf(model(Xt[idx]), yt[idx])
            loss.backward()
            opt.step()
            tot += float(loss) * len(idx)
        model.eval()
        with torch.no_grad():
            vl = float(lossf(model(Xv), yv))
        history.append({"epoch": ep, "train_loss": round(tot / len(Xt), 4), "val_loss": round(vl, 4)})
        progress.update(stage=f"train_{kind}", epoch=ep + 1, epochs=epochs, train_loss=history[-1]["train_loss"],
                        val_loss=history[-1]["val_loss"], message=f"{kind} epoch {ep + 1}/{epochs} "
                        f"train={history[-1]['train_loss']} val={history[-1]['val_loss']}")
        if vl < best - 1e-4:
            best, bad = vl, 0
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "epoch": ep, "best": best,
                    "history": history, "best_state": best_state, "n_in": n_in, "n_out": n_out}, ck)
        if bad >= patience:
            progress.update(message=f"{kind}: early stop at epoch {ep + 1}")
            break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        pv = torch.softmax(model(Xv), -1).cpu().numpy()
    return model.cpu(), {"history": history, "val": metrics(pv, yva), "device": str(dev)}


def export_onnx(model, example: np.ndarray, path: Path) -> None:
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    x = torch.tensor(example[:1])
    torch.onnx.export(model, x, str(path), input_names=["x"], output_names=["logits"],
                      dynamic_axes={"x": {0: "batch"}, "logits": {0: "batch"}}, opset_version=17,
                      dynamo=False)


def verify_onnx(path: Path, model, example: np.ndarray) -> float:
    """Max |torch - onnxruntime| on example inputs."""
    import onnxruntime as ort
    import torch

    sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    a = sess.run(None, {"x": example})[0]
    with torch.no_grad():
        b = model(torch.tensor(example)).numpy()
    return float(np.abs(a - b).max())


class Registry:
    """models/registry.json: every trained version with its metrics."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.file = self.root / "registry.json"

    def load(self) -> dict:
        if self.file.exists():
            return json.loads(self.file.read_text(encoding="utf-8"))
        return {"versions": [], "active": {}}

    def add(self, entry: dict, make_active_if_better: bool = True) -> dict:
        reg = self.load()
        reg["versions"].append(entry)
        m = entry["map"]
        cur = reg["active"].get(m)
        cur_entry = next((v for v in reg["versions"] if v["version"] == cur), None)
        if make_active_if_better and entry.get("best_kind"):
            if cur_entry is None or entry["best_val"]["nll"] <= cur_entry["best_val"]["nll"]:
                reg["active"][m] = entry["version"]
        self.root.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(reg, indent=1), encoding="utf-8")
        return reg

    def set_active(self, map_name: str, version: str) -> None:
        reg = self.load()
        if not any(v["version"] == version for v in reg["versions"]):
            raise KeyError(version)
        reg["active"][map_name] = version
        self.file.write_text(json.dumps(reg, indent=1), encoding="utf-8")

    def compare(self, map_name: str) -> list[dict]:
        return [
            {"version": v["version"], "created": v["created"], "best_kind": v.get("best_kind"),
             "val": v.get("results", {}), "val_demos": v.get("split", {}).get("val_demos")}
            for v in self.load()["versions"] if v["map"] == map_name
        ]


def eval_markov(tr, va, n_places: int) -> tuple[MarkovBaseline, dict]:
    m = MarkovBaseline(n_places)
    m.fit(tr["cur"].to_numpy(), tr["label"].to_numpy(), (tr["side"] == "T").to_numpy(), tr["elapsed"].to_numpy())
    p = m.predict_proba(va["cur"].to_numpy(), (va["side"] == "T").to_numpy(), va["elapsed"].to_numpy())
    return m, metrics(p, va["label"].to_numpy())


def eval_stay(va, n_places: int) -> dict:
    """Trivial 'stays in the same place' predictor for reference."""
    p = np.full((len(va), n_places), 0.02 / max(1, n_places - 1))
    p[np.arange(len(va)), va["cur"].to_numpy()] = 0.98
    return metrics(p, va["label"].to_numpy())


__all__ = ["Progress", "train_neural", "export_onnx", "verify_onnx", "Registry", "eval_markov", "eval_stay", "softmax"]
