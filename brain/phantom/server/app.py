"""Phantom brain process: plugin bridge (TCP) + REST API + dashboard host.

    python -m phantom.server.app            (start.bat does this)

Everything the dashboard shows comes from here and reflects real state:
plugin connection, probe results, session/attempt, AI latency, training
progress (written by the training subprocess), stats from SQLite.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import logging.handlers
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..core.types import WorldState
from ..difficulty.adaptive import recommend
from ..difficulty.levels import ADAPTIVE, LEVELS
from ..maps.knowledge import MapKnowledge, MapRegistry
from ..ml import extract as ex
from ..ml.policy import PolicyPrior, resolve_model_dir
from ..ml.train import Registry
from ..profiles.profile import Profile, ProfileStore, blend
from ..stats.db import StatsDB
from ..util.config import ROOT, load_config
from .manager import ServerManager
from .runtime import BrainRuntime
from .session import SessionController

log = logging.getLogger("phantom.app")


class Hub:
    def __init__(self):
        self.cfg = load_config()
        for d in (self.cfg.runtime_dir, self.cfg.logs_dir, self.cfg.data_dir, self.cfg.demos_dir):
            Path(d).mkdir(parents=True, exist_ok=True)
        self.maps = MapRegistry(self.cfg.maps_dir)
        self.profiles = ProfileStore(self.cfg.profiles_dir)
        self.db = StatsDB(self.cfg.db_path)
        self.server = ServerManager(self.cfg)
        self.scenarios_dir = ROOT / "scenarios"
        self.scenarios_dir.mkdir(exist_ok=True)
        self.writer: asyncio.StreamWriter | None = None
        self.plugin_hello: dict = {}
        self.probe: dict = self.db.get_kv("last_probe", {})
        self.plugin_connected_at = 0.0
        self.snapshots = 0
        self.last_snapshot_t = 0.0
        self.last_world_brief: dict = {}
        self.bridge_errors: list[str] = []
        self.scenario_results: list[dict] = []
        self.priors: dict[str, PolicyPrior | None] = {}
        self.train_proc: subprocess.Popen | None = None
        self.rtt_ms: float | None = None
        # PHANTOM_RECORD=1: write player trajectories (8 Hz) to runtime/recordings for the blind test
        self.record = os.environ.get("PHANTOM_RECORD") == "1"
        self._rec_file = None
        self.controller = SessionController(self._runtime_for, self.db, self.profiles, self.maps, self.scenarios_dir,
                                            self.cfg.cache_dir, self.send)

    # --------------------------------------------------------- runtime/prior
    def prior(self, map_name: str) -> PolicyPrior | None:
        if map_name not in self.priors:
            d = resolve_model_dir(self.cfg.models_dir, map_name)
            try:
                self.priors[map_name] = PolicyPrior(d) if d else None
            except Exception as e:
                log.warning("cannot load model for %s: %s", map_name, e)
                self.priors[map_name] = None
        return self.priors[map_name]

    def _runtime_for(self, mk: MapKnowledge) -> BrainRuntime:
        from ..memory.memory import OpponentModel

        om = OpponentModel()
        om.counts = self.db.get_kv("opponent_model", {}) or {}
        return BrainRuntime(mk, seed=int(time.time()) & 0xFFFF, opponent=om, policy_prior=self.prior(mk.map_name))

    # ---------------------------------------------------------------- bridge
    def send(self, msg: dict) -> None:
        if self.writer is None:
            return
        try:
            self.writer.write((json.dumps(msg, separators=(",", ":")) + "\n").encode())
        except Exception as e:
            self.bridge_errors.append(f"{time.strftime('%H:%M:%S')} send: {e}")

    async def handle_plugin(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.writer is not None:
            try:
                self.writer.close()
            except Exception:
                pass
        self.writer = writer
        self.plugin_connected_at = time.time()
        log.info("plugin connected from %s", writer.get_extra_info("peername"))
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError as e:
                    self.bridge_errors.append(f"bad json: {e}")
                    continue
                try:
                    self.dispatch(msg)
                except Exception as e:  # never drop the connection on a brain bug
                    log.exception("dispatch failed")
                    self.bridge_errors.append(f"{time.strftime('%H:%M:%S')} {type(e).__name__}: {e}")
                    self.bridge_errors = self.bridge_errors[-50:]
                await writer.drain()
        finally:
            if self.writer is writer:
                self.writer = None
            log.info("plugin disconnected")

    def dispatch(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "snapshot":
            self.snapshots += 1
            self.last_snapshot_t = time.time()
            world = WorldState.from_json(msg)
            self.last_world_brief = {
                "map": world.map_name, "tick": world.tick, "phase": world.round.phase, "round": world.round.number,
                "time_left": round(world.round.time_left, 1), "score": [world.round.score_t, world.round.score_ct],
                "players": [{"slot": p.slot, "name": p.name, "bot": p.is_bot, "team": p.team.name, "alive": p.alive,
                             "hp": p.health, "place": p.place} for p in world.players.values()],
            }
            if self.record and self.snapshots % 4 == 0:  # 8 Hz trajectories for the blind test
                self._record(world)
            cmds = self.controller.on_snapshot(world)
            if cmds:
                self.send({"type": "commands", "tick": world.tick, "bots": cmds})
            if self.controller.runtime is not None and self.snapshots % 320 == 0:
                self.db.set_kv("opponent_model", self.controller.runtime.opponent.counts)
        elif t == "hello":
            self.plugin_hello = msg
            if msg.get("probe"):
                try:
                    self.probe = json.loads(msg["probe"])
                except Exception:
                    pass
        elif t == "probe_result":
            self.probe = msg
            self.db.set_kv("last_probe", msg)
        elif t == "round_end":
            self.controller.on_round_end(int(msg.get("winner", 0)))
        elif t == "scenario_result":
            self.scenario_results = (self.scenario_results + [msg])[-30:]
        elif t == "nav_export":
            self._merge_nav_export(msg)
        elif t == "chat_command":
            self._chat(msg)
        elif t == "pong":
            self.rtt_ms = (time.time() - float(msg.get("t", 0))) * 1000.0

    def _record(self, world: WorldState) -> None:
        if self._rec_file is None:
            d = Path(self.cfg.runtime_dir) / "recordings"
            d.mkdir(parents=True, exist_ok=True)
            self._rec_file = open(d / f"{time.strftime('%Y%m%d_%H%M%S')}_{world.map_name}.jsonl", "a", encoding="utf-8")
        self._rec_file.write(json.dumps({
            "t": round(world.time, 3), "round": world.round.number, "map": world.map_name,
            "players": [{"slot": p.slot, "is_bot": p.is_bot, "alive": p.alive, "pos": p.pos.to_list(),
                         "yaw": round(p.yaw, 2), "pitch": round(p.pitch, 2)} for p in world.players.values()],
        }, separators=(",", ":")) + "\n")

    def _merge_nav_export(self, msg: dict) -> None:
        """In-game spawns/bombsites override demo-derived ones; areas kept if awpy nav exists."""
        m = msg["map"]
        d = self.cfg.maps_dir / m
        d.mkdir(parents=True, exist_ok=True)
        (d / "nav_ingame.json").write_text(json.dumps(msg), encoding="utf-8")
        nav_f = d / "nav.json"
        if nav_f.exists():
            nav = json.loads(nav_f.read_text(encoding="utf-8"))
            if msg.get("spawns_t"):
                nav["spawns_t"], nav["spawns_ct"] = msg["spawns_t"], msg.get("spawns_ct", [])
                nav["spawns_source"] = "in-game spawn entities"
            if msg.get("bombsites"):
                nav["bombsites"] = msg["bombsites"]
                nav["bombsites_source"] = "in-game func_bomb_target"
        else:
            nav = {k: msg[k] for k in ("map", "areas", "spawns_t", "spawns_ct", "bombsites")}
            nav["source"] = msg.get("source", "in-game")
        nav_f.write_text(json.dumps(nav, separators=(",", ":")), encoding="utf-8")
        self.maps.invalidate(m)

    def _chat(self, msg: dict) -> None:
        text = (msg.get("text") or "").strip().lower()
        c = self.controller
        if text in ("next", "skip", "n"):
            c.skip()
        elif text in ("stop",):
            c.stop()
        elif text.startswith("mode ") and self.last_world_brief:
            c.start(text.split()[1], self.last_world_brief.get("map", self.cfg.default_map), c.difficulty, {})
        elif text.startswith("mark") and self.last_world_brief:
            # save the user's current position into a scenario draft
            slot = msg.get("slot")
            name = text[4:].strip() or "mark"
            f = self.scenarios_dir / "_marks.json"
            marks = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
            p = next((p for p in self.last_world_brief.get("players", []) if p["slot"] == slot), None)
            marks.append({"name": name, "slot": slot, "t": time.time(), "player": p, "map": self.last_world_brief.get("map")})
            f.write_text(json.dumps(marks, indent=1), encoding="utf-8")
        self.send({"type": "scenario", "id": "chat", "actions": [{"op": "msg", "text": f"ok: {text}"}]})

    # --------------------------------------------------------------- status
    def plugin_status(self) -> dict:
        return {
            "connected": self.writer is not None,
            "since": self.plugin_connected_at or None,
            "hello": self.plugin_hello,
            "snapshots": self.snapshots,
            "snapshot_age_s": round(time.time() - self.last_snapshot_t, 2) if self.last_snapshot_t else None,
            "rtt_ms": self.rtt_ms,
            "probe": self.probe,
            "errors": self.bridge_errors[-10:],
            "scenario_results": self.scenario_results[-5:],
        }

    def training_status(self) -> dict:
        f = Path(self.cfg.runtime_dir) / "training_status.json"
        st = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"stage": "idle"}
        st["running"] = self.train_proc is not None and self.train_proc.poll() is None
        if self.train_proc is not None and self.train_proc.poll() is not None:
            st["exit_code"] = self.train_proc.returncode
        return st


hub: Hub | None = None


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    global hub
    hub = Hub()
    srv = await asyncio.start_server(hub.handle_plugin, hub.cfg.bridge_host, hub.cfg.bridge_port)
    log.info("bridge listening on %s:%s", hub.cfg.bridge_host, hub.cfg.bridge_port)

    async def pinger():
        while True:
            await asyncio.sleep(2.0)
            if hub.writer is not None:
                hub.send({"type": "ping", "t": time.time()})
                try:
                    await hub.writer.drain()
                except Exception:
                    pass

    task = asyncio.create_task(pinger())
    try:
        yield
    finally:
        task.cancel()
        if hub.writer is not None:
            hub.writer.close()
        srv.close()
        await srv.wait_closed()
        if hub.train_proc is not None and hub.train_proc.poll() is None:
            hub.train_proc.terminate()
        hub.db.set_kv("opponent_model", hub.controller.runtime.opponent.counts) if hub.controller.runtime else None


app = FastAPI(title="Phantom AI", version="0.1.0", lifespan=lifespan)


def H() -> Hub:
    assert hub is not None
    return hub


# ----------------------------------------------------------------- models
class SessionStart(BaseModel):
    mode: str
    map: str = "de_mirage"
    difficulty: str = "faceit10"
    settings: dict = {}


class TrainStart(BaseModel):
    epochs: int = 30
    models: list[str] = ["mlp", "gru"]
    val_demo: list[str] | None = None
    resume: bool = True


class BlendReq(BaseModel):
    id: str
    name: str
    components: dict[str, float]


# ----------------------------------------------------------------- status
def _system() -> dict:
    out: dict = {"platform": platform.platform(), "python": sys.version.split()[0]}
    try:
        import psutil

        out["cpu_percent"] = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        out["ram_used_gb"] = round((vm.total - vm.available) / 2**30, 2)
        out["ram_total_gb"] = round(vm.total / 2**30, 2)
        out["brain_rss_mb"] = round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception as e:
        out["psutil"] = f"unavailable: {e}"
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            r = subprocess.run([smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
            name, util, used, total = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
            out["gpu"] = {"name": name, "util_percent": float(util), "mem_used_mb": float(used), "mem_total_mb": float(total)}
        except Exception as e:
            out["gpu"] = {"error": str(e)}
    else:
        out["gpu"] = None
    return out


@app.get("/api/status")
def status():
    h = H()
    ctrl = h.controller
    prior = ctrl.runtime.prior.perf() if ctrl.runtime and ctrl.runtime.prior else None
    return {
        "time": time.time(),
        "plugin": h.plugin_status(),
        "server": h.server.status(),
        "session": ctrl.state(),
        "world": h.last_world_brief,
        "model": prior,
        "training": h.training_status(),
        "system": _system(),
    }


# ---------------------------------------------------------------- server
@app.post("/api/server/start")
def server_start(map: str | None = None):
    try:
        return H().server.start(map)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/server/stop")
def server_stop():
    return H().server.stop()


@app.get("/api/server/log")
def server_log(n: int = 200):
    return {"lines": H().server.tail_log(n)}


@app.post("/api/plugin/{action}")
def plugin_action(action: str, driver: str | None = None, map: str | None = None):
    h = H()
    if h.writer is None:
        raise HTTPException(409, "plugin is not connected")
    if action == "probe":
        h.send({"type": "probe"})
    elif action == "export_map":
        h.send({"type": "export_map"})
    elif action == "driver":
        h.send({"type": "set_driver", "driver": driver or "auto"})
    elif action == "change_map":
        h.send({"type": "scenario", "id": "map", "actions": [{"op": "change_map", "map": map}]})
    else:
        raise HTTPException(404, action)
    return {"sent": action}


# ---------------------------------------------------------------- session
@app.get("/api/modes")
def modes():
    return [m.info() for m in H().controller.modes.values()]


@app.post("/api/session/start")
def session_start(req: SessionStart):
    try:
        return H().controller.start(req.mode, req.map, req.difficulty, req.settings)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/session/stop")
def session_stop():
    H().controller.stop()
    return H().controller.state()


@app.post("/api/session/skip")
def session_skip():
    H().controller.skip()
    return H().controller.state()


# ------------------------------------------------------------------ maps
@app.get("/api/maps")
def maps():
    h = H()
    out = []
    for c in h.maps.configs():
        mk = h.maps.knowledge(c["map"]) if c["has_nav"] else None
        c["areas"] = len(mk.areas) if mk else 0
        c["places"] = mk.places() if mk else []
        c["spawns"] = {"T": len(mk.spawns_t), "CT": len(mk.spawns_ct)} if mk else {}
        c["model"] = str(resolve_model_dir(h.cfg.models_dir, c["map"]) or "")
        out.append(c)
    return out


# -------------------------------------------------------------- profiles
@app.get("/api/profiles")
def profiles():
    return [p.to_json() for p in H().profiles.list()]


@app.post("/api/profiles")
def profile_save(d: dict):
    try:
        p = Profile.from_json(d)
        if p.provenance == "demo_derived":
            raise ValueError("demo_derived profiles can only be created by the fitting pipeline")
        H().profiles.save(p)
        return p.to_json()
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/profiles/blend")
def profile_blend(req: BlendReq):
    st = H().profiles
    try:
        comps = [st.get(k) for k in req.components]
        p = blend(comps, list(req.components.values()), req.id, req.name)
        st.save(p)
        return p.to_json()
    except Exception as e:
        raise HTTPException(400, str(e))


@app.delete("/api/profiles/{pid}")
def profile_delete(pid: str):
    H().profiles.delete(pid)
    return {"deleted": pid}


# ------------------------------------------------------------- difficulty
@app.get("/api/difficulty")
def difficulty():
    h = H()
    return {"levels": [vars(l) for l in LEVELS.values()] + [{"id": ADAPTIVE, "name_ru": "Адаптивный", "name_en": "Adaptive"}],
            "adaptive": h.controller.adaptive.to_json(), "current_adaptive_level": vars(h.controller.adaptive.level()),
            "calibration": h.db.get_kv("calibration", None)}


# ------------------------------------------------------------------ demos
@app.get("/api/demos")
def demos():
    h = H()
    out = []
    for f in ex.discover(h.cfg.demos_dir):
        did = ex.demo_id(f)
        cached = (h.cfg.cache_dir / did / "meta.json").exists()
        meta = json.loads((h.cfg.cache_dir / did / "meta.json").read_text(encoding="utf-8")) if cached else None
        out.append({"file": f.name, "size_mb": round(f.stat().st_size / 2**20, 1), "demo_id": did, "parsed": cached,
                    "map": meta["map"] if meta else None, "rows": meta["rows"] if meta else None})
    return out


@app.post("/api/demos/validate")
def demos_validate():
    return [ex.info_dict(ex.validate(f)) for f in ex.discover(H().cfg.demos_dir)]


@app.post("/api/demos/upload")
async def demos_upload(file: UploadFile = File(...)):
    name = Path(file.filename or "upload.dem").name
    if not name.lower().endswith(".dem"):
        raise HTTPException(400, "only .dem files")
    dst = H().cfg.demos_dir / name
    with open(dst, "wb") as f:
        while chunk := await file.read(1 << 20):
            f.write(chunk)
    info = ex.validate(dst)
    if not info.valid:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, f"rejected: {info.error}")
    return ex.info_dict(info)


@app.delete("/api/demos/{name}")
def demos_delete(name: str):
    p = H().cfg.demos_dir / Path(name).name
    p.unlink(missing_ok=True)
    return {"deleted": p.name}


@app.get("/api/demo_rounds")
def demo_rounds():
    from ..ml.rounds import list_rounds

    return list_rounds(H().cfg.cache_dir)


# --------------------------------------------------------------- training
@app.post("/api/training/start")
def training_start(req: TrainStart):
    h = H()
    if h.train_proc is not None and h.train_proc.poll() is None:
        raise HTTPException(409, "training already running")
    args = [sys.executable, "-m", "phantom.ml.pipeline", "run", "--epochs", str(req.epochs), "--models", *req.models]
    for v in req.val_demo or []:
        args += ["--val-demo", v]
    if not req.resume:
        args.append("--no-resume")
    logf = open(Path(h.cfg.logs_dir) / "training.log", "ab")
    h.train_proc = subprocess.Popen(args, cwd=str(ROOT / "brain"), stdout=logf, stderr=subprocess.STDOUT,
                                    env={**os.environ, "PYTHONPATH": str(ROOT / "brain")})
    return {"pid": h.train_proc.pid}


@app.post("/api/training/stop")
def training_stop():
    h = H()
    if h.train_proc is not None and h.train_proc.poll() is None:
        h.train_proc.terminate()
    return h.training_status()


@app.get("/api/training/status")
def training_status():
    return H().training_status()


@app.get("/api/models")
def models():
    h = H()
    reg = Registry(h.cfg.models_dir).load()
    pre = []
    for d in sorted((h.cfg.models_dir / "pretrained").glob("*/meta.json")):
        m = json.loads(d.read_text(encoding="utf-8"))
        pre.append({"map": m["map"], "version": m["version"], "results": m["results"], "split": m["split"], "pretrained": True})
    return {"registry": reg, "pretrained": pre}


@app.post("/api/models/activate")
def models_activate(map: str, version: str):
    h = H()
    reg = Registry(h.cfg.models_dir)
    if version == "pretrained":  # fall back to models/pretrained/<map>
        d = reg.load()
        d.get("active", {}).pop(map, None)
        if reg.file.exists():
            reg.file.write_text(json.dumps(d, indent=1), encoding="utf-8")
    else:
        try:
            reg.set_active(map, version)
        except KeyError:
            raise HTTPException(404, version)
    h.priors.pop(map, None)
    return {"active": version}


# ------------------------------------------------------------------ stats
_PERIOD = {"day": 86400, "week": 7 * 86400, "month": 30 * 86400, "all": None}


@app.get("/api/stats/summary")
def stats_summary(period: str = "all"):
    sec = _PERIOD.get(period)
    since = time.time() - sec if sec else 0.0
    db = H().db
    return {"period": period, "summary": db.summary(since), "by_mode": db.by("mode", since), "by_zone": db.by("zone", since),
            "by_profile": db.by("profile", since), "by_difficulty": db.by("difficulty", since), "hardest": db.hardest()}


@app.get("/api/stats/progress")
def stats_progress(bucket: str = "day"):
    if bucket not in ("day", "week", "month"):
        raise HTTPException(400, bucket)
    return H().db.progress(bucket)


@app.get("/api/stats/history")
def stats_history(limit: int = 200, mode: str | None = None):
    return {"attempts": H().db.attempts(limit, mode), "sessions": H().db.sessions(50)}


@app.get("/api/stats/recommendations")
def stats_recommendations():
    return recommend(H().db, limit=5)


@app.get("/api/stats/ratings")
def stats_ratings():
    return H().db.ratings()


@app.get("/api/stats/ttfs")
def stats_ttfs():
    return H().db.ttfs_series()


# ------------------------------------------------------------- scenarios
@app.get("/api/scenarios")
def scenarios():
    return H().controller.modes["custom"].list()


@app.post("/api/scenarios/{name}")
def scenario_save(name: str, d: dict):
    from ..modes.catalog import CustomScenario

    try:
        CustomScenario.validate(d)
    except ValueError as e:
        raise HTTPException(400, str(e))
    fn = Path(name).stem + ".json"
    (H().scenarios_dir / fn).write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"saved": fn}


@app.get("/api/scenarios/{name}")
def scenario_get(name: str):
    f = H().scenarios_dir / Path(name).name
    if not f.exists():
        raise HTTPException(404, name)
    return json.loads(f.read_text(encoding="utf-8"))


@app.delete("/api/scenarios/{name}")
def scenario_delete(name: str):
    (H().scenarios_dir / Path(name).name).unlink(missing_ok=True)
    return {"deleted": name}


# --------------------------------------------------------------- settings
EDITABLE = {"bridge_port", "api_port", "server_port", "default_map", "language", "awpy_data_version"}


def _config_file() -> Path:
    return Path(os.environ.get("PHANTOM_CONFIG", ROOT / "config" / "phantom.json"))


@app.get("/api/settings")
def settings_get():
    f = _config_file()
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


@app.post("/api/settings")
def settings_set(d: dict):
    bad = set(d) - EDITABLE
    if bad:
        raise HTTPException(400, f"not editable from the dashboard: {sorted(bad)}")
    f = _config_file()
    cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    cur.update(d)
    f.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"saved": sorted(d), "note": "ports take effect after restart"}


# ------------------------------------------------------------ diagnostics
@app.get("/api/diagnostics")
def diagnostics():
    h = H()
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})

    for mod in ("numpy", "pandas", "torch", "onnxruntime", "demoparser2", "awpy", "fastapi"):
        try:
            m = __import__(mod)
            add(f"python: {mod}", True, getattr(m, "__version__", ""))
        except Exception as e:
            add(f"python: {mod}", False, e)
    try:
        import torch

        add("CUDA for training", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU only")
    except Exception as e:
        add("CUDA for training", False, e)
    try:
        import onnxruntime as ort

        add("ONNX Runtime providers", True, ", ".join(ort.get_available_providers()))
    except Exception as e:
        add("ONNX Runtime providers", False, e)
    for c in h.maps.configs():
        add(f"map data: {c['map']}", c["has_nav"], "nav.json" + (" + stats.json" if c["has_stats"] else " (no demo stats yet)"))
    geo = Path(h.cfg.awpy_data_dir or "") / h.cfg.awpy_data_version / "geometry"
    add("map geometry for demo reaction-time analysis", geo.exists(), geo)
    s = h.server.status()
    add("CS2 dedicated server installed", s["cs2_exe"], s["paths"]["cs2_exe"])
    add("Metamod installed + gameinfo.gi", s["metamod"] and s["metamod_in_gameinfo"], s["paths"]["metamod"])
    add("CounterStrikeSharp installed", s["css"], s["paths"]["css"])
    add("Phantom plugin installed", s["plugin"], s["paths"]["plugin"])
    add("plugin connected to brain", h.writer is not None, h.plugin_hello.get("driver", ""))
    pr = h.probe or {}
    add("phantom_probe executed", bool(pr), pr.get("recommended_driver", "run `phantom_probe` in the server console"))
    if pr:
        for k in ("trace_works", "teleport_works", "fields_drive_movement", "fields_drive_fire", "backend_drive_movement",
                  "backend_drive_fire", "angles_persist_with_native_ai"):
            if k in pr:
                add(f"probe: {k}", pr[k], "")
    add("stats database", h.db.path.exists(), h.db.path)
    return {"checks": checks, "bridge_errors": h.bridge_errors[-20:]}


# ----------------------------------------------------------------- static
_DIST = ROOT / "dashboard" / "dist"


@app.get("/")
def index():
    if (_DIST / "index.html").exists():
        return FileResponse(_DIST / "index.html")
    return JSONResponse({"error": "dashboard not built: run install.bat (npm run build in dashboard/)"}, 503)


if (_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")


def main() -> None:
    import uvicorn

    cfg = load_config()
    Path(cfg.logs_dir).mkdir(parents=True, exist_ok=True)
    handlers = [logging.StreamHandler(sys.stdout),
                logging.handlers.RotatingFileHandler(Path(cfg.logs_dir) / "brain.log", maxBytes=5_000_000, backupCount=3,
                                                     encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(app, host=cfg.api_host, port=cfg.api_port, log_level="info")


if __name__ == "__main__":
    main()
