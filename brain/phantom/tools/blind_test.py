"""Blind test: can a person tell bot movement from human movement?

Design
------
* Clips: 10-second windows of ONE player, top-down: position (x, y), view yaw/pitch
  and speed at 8 Hz, plus the map's nav outline for context.  Names, weapons,
  team, HUD and absolute time are removed.  Clips start when the player is alive
  and moving, and are shifted to start at t=0.
* Sources:
    humans — a held-out demo (never used for training), from data/cache;
    bots   — recordings of real game sessions (runtime/recordings/*.jsonl, made
             by the brain when ``PHANTOM_RECORD=1``) or, for a pipeline dry run
             only, the simulation harness (``--bots sim``; says so in key.json).
* Equal numbers of each, shuffled with a seed; the answer key is written to a
  separate file the rater must not open.
* Rater opens viewer.html (self-contained, no network), labels each clip
  bot/human, downloads answers.json.
* ``score`` computes accuracy and a two-sided binomial test against 50 %.
  Accuracy near 50 % (p > 0.05) means the rater could not distinguish them.

    python -m phantom.tools.blind_test export --humans 8da81ba2cfa29e3d --bots runtime/recordings/x.jsonl --n 20
    python -m phantom.tools.blind_test score --dir runtime/blind_test/<id> --answers answers.json
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

from ..util.config import load_config

HZ = 8
SECONDS = 10


def _clip_ok(rows: list[dict]) -> bool:
    if len(rows) < HZ * SECONDS:
        return False
    d = sum(math.hypot(b["x"] - a["x"], b["y"] - a["y"]) for a, b in zip(rows, rows[1:]))
    return d > 300  # moved at least ~300 units in 10 s


def _normalise(rows: list[dict]) -> list[list[float]]:
    return [[round(r["x"], 1), round(r["y"], 1), round(r["yaw"], 1), round(r["pitch"], 1)] for r in rows[: HZ * SECONDS]]


def human_clips(cfg, demo_id: str, n: int, rng: random.Random) -> list[list[list[float]]]:
    from ..ml import extract as ex

    df, _, _ = ex.load_cache([Path(cfg.cache_dir) / demo_id])
    df, _ = ex.clean(df)
    step = max(1, round(64 / HZ / 4))  # cache stride is 4 ticks (16 Hz) -> take every 2nd row for 8 Hz
    clips = []
    groups = list(df.sort_values("tick").groupby(["steamid", "total_rounds_played"]))
    rng.shuffle(groups)
    for _, g in groups:
        rows = [{"x": r.X, "y": r.Y, "yaw": r.yaw, "pitch": r.pitch} for r in g.iloc[::step].itertuples()]
        if len(rows) < HZ * SECONDS:
            continue
        start = rng.randrange(0, len(rows) - HZ * SECONDS + 1)
        seg = rows[start:start + HZ * SECONDS]
        if _clip_ok(seg):
            clips.append(_normalise(seg))
        if len(clips) >= n:
            break
    return clips


def recording_clips(path: Path, n: int, rng: random.Random) -> list[list[list[float]]]:
    per: dict[tuple, list[dict]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = json.loads(line)
        for p in s["players"]:
            if p.get("is_bot") and p.get("alive"):
                per.setdefault((p["slot"], s["round"]), []).append({"x": p["pos"][0], "y": p["pos"][1],
                                                                    "yaw": p["yaw"], "pitch": p["pitch"]})
    clips = []
    keys = list(per)
    rng.shuffle(keys)
    for k in keys:
        rows = per[k]
        if len(rows) < HZ * SECONDS:
            continue
        start = rng.randrange(0, len(rows) - HZ * SECONDS + 1)
        seg = rows[start:start + HZ * SECONDS]
        if _clip_ok(seg):
            clips.append(_normalise(seg))
        if len(clips) >= n:
            break
    return clips


def sim_clips(cfg, map_name: str, n: int, seed: int) -> list[list[list[float]]]:
    from ..core.types import Team
    from ..difficulty.levels import LEVELS
    from ..maps.knowledge import MapKnowledge
    from ..profiles.profile import ProfileStore
    from ..server.runtime import BotSpec, BrainRuntime
    from ..sim.world import SimWorld

    mk = MapKnowledge.load(cfg.maps_dir / map_name / "nav.json")
    w, rt = SimWorld(mk, seed=seed), BrainRuntime(mk, seed=seed)
    ps = ProfileStore(cfg.profiles_dir).list()
    for i in range(10):
        w.add_player(i + 1, f"b{i}", Team.T if i < 5 else Team.CT)
        rt.set_bot(BotSpec(i + 1, ps[i % len(ps)], LEVELS["faceit10"]))
    rng = random.Random(seed)
    clips: list = []
    while len(clips) < n:
        w.start_round()
        per: dict[int, list[dict]] = {}
        k = 0
        while True:
            ws = w.snapshot()
            w.apply(rt.step(ws))
            if k % 4 == 0:  # 32 Hz -> 8 Hz
                for p in ws.players.values():
                    if p.alive:
                        per.setdefault(p.slot, []).append({"x": p.pos.x, "y": p.pos.y, "yaw": p.yaw, "pitch": p.pitch})
            k += 1
            if w.advance():
                break
        for rows in per.values():
            if len(rows) >= HZ * SECONDS:
                start = rng.randrange(0, len(rows) - HZ * SECONDS + 1)
                seg = rows[start:start + HZ * SECONDS]
                if _clip_ok(seg):
                    clips.append(_normalise(seg))
    return clips[:n]


def outline(cfg, map_name: str) -> list[list[float]]:
    nav = json.loads((cfg.maps_dir / map_name / "nav.json").read_text(encoding="utf-8"))
    return [[round(a["min"][0]), round(a["min"][1]), round(a["max"][0]), round(a["max"][1])] for a in nav["areas"]]


VIEWER = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Blind test</title>
<style>body{background:#16181c;color:#e6e6e6;font:14px system-ui;margin:0;display:flex;gap:16px;padding:16px}
canvas{background:#0f1013;border-radius:8px}button{background:#2a2e35;color:#eee;border:1px solid #3a3f47;border-radius:6px;padding:8px 14px;margin:4px;cursor:pointer}
button.sel{background:#4b6cb7}.side{min-width:260px}</style></head><body>
<canvas id="c" width="720" height="720"></canvas><div class="side">
<h3>Слепой тест / Blind test</h3><div id="info"></div>
<p><button onclick="mark('human')" id="bh">Человек / Human</button><button onclick="mark('bot')" id="bb">Бот / Bot</button></p>
<p><button onclick="go(-1)">◀</button><button onclick="play()">▶ replay</button><button onclick="go(1)">▶</button></p>
<p><button onclick="save()">Скачать answers.json</button></p>
<p style="opacity:.7">Точка — игрок, линия — направление взгляда, след — путь. Ответы хранятся в браузере до скачивания.</p></div>
<script>const D=__DATA__;let i=0,f=0,timer=null;const A=JSON.parse(localStorage.getItem('bt_'+D.id)||'{}');
const c=document.getElementById('c'),x=c.getContext('2d');
function bounds(cl){let a=1e9,b=1e9,e=-1e9,g=-1e9;for(const p of cl){a=Math.min(a,p[0]);b=Math.min(b,p[1]);e=Math.max(e,p[0]);g=Math.max(g,p[1])}
const m=900,cx=(a+e)/2,cy=(b+g)/2,s=Math.max(e-a,g-b)+2*m;return {cx,cy,s}}
function draw(){const cl=D.clips[i].points,B=bounds(cl),k=720/B.s,T=(px,py)=>[(px-B.cx)*k+360,360-(py-B.cy)*k];
x.clearRect(0,0,720,720);x.fillStyle='#262a31';for(const r of D.outline){const [a,b]=T(r[0],r[3]),[e,g]=T(r[2],r[1]);if(e<0||a>720||g<0||b>720)continue;x.fillRect(a,b,e-a,g-b)}
x.strokeStyle='#6c8cd5';x.lineWidth=2;x.beginPath();for(let j=0;j<=f;j++){const [a,b]=T(cl[j][0],cl[j][1]);j?x.lineTo(a,b):x.moveTo(a,b)}x.stroke();
const p=cl[f],[a,b]=T(p[0],p[1]),yw=p[2]*Math.PI/180;x.strokeStyle='#ffd166';x.beginPath();x.moveTo(a,b);x.lineTo(a+40*Math.cos(yw),b-40*Math.sin(yw));x.stroke();
x.fillStyle='#ef476f';x.beginPath();x.arc(a,b,6,0,7);x.fill();
document.getElementById('info').textContent=`Клип ${i+1}/${D.clips.length} · t=${(f/8).toFixed(1)} c · ответов ${Object.keys(A).length}`;
document.getElementById('bh').className=A[D.clips[i].id]=='human'?'sel':'';document.getElementById('bb').className=A[D.clips[i].id]=='bot'?'sel':''}
function play(){clearInterval(timer);f=0;timer=setInterval(()=>{f++;if(f>=D.clips[i].points.length){f=D.clips[i].points.length-1;clearInterval(timer)}draw()},125)}
function go(d){i=(i+d+D.clips.length)%D.clips.length;play()}
function mark(v){A[D.clips[i].id]=v;localStorage.setItem('bt_'+D.id,JSON.stringify(A));draw()}
function save(){const b=new Blob([JSON.stringify({test:D.id,answers:A},null,1)],{type:'application/json'});const u=URL.createObjectURL(b);const l=document.createElement('a');l.href=u;l.download='answers.json';l.click()}
play();</script></body></html>"""


def export(a) -> Path:
    cfg = load_config()
    rng = random.Random(a.seed)
    hum = human_clips(cfg, a.humans, a.n, rng)
    if a.bots == "sim":
        bots, bot_src = sim_clips(cfg, a.map, a.n, a.seed), "simulation harness (pipeline dry run, NOT in-game)"
    else:
        bots, bot_src = recording_clips(Path(a.bots), a.n, rng), f"in-game recording {Path(a.bots).name}"
    n = min(len(hum), len(bots))
    if n == 0:
        raise SystemExit(f"not enough clips: humans {len(hum)}, bots {len(bots)}")
    items = [("human", c) for c in hum[:n]] + [("bot", c) for c in bots[:n]]
    rng.shuffle(items)
    tid = time.strftime("%Y%m%d_%H%M%S")
    out = Path(cfg.runtime_dir) / "blind_test" / tid
    out.mkdir(parents=True, exist_ok=True)
    clips = [{"id": f"c{i + 1:03d}", "points": c} for i, (_, c) in enumerate(items)]
    key = {"test": tid, "map": a.map, "humans_demo": a.humans, "bots_source": bot_src,
           "labels": {f"c{i + 1:03d}": lab for i, (lab, _) in enumerate(items)}}
    (out / "key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    data = {"id": tid, "clips": clips, "outline": outline(cfg, a.map)}
    (out / "viewer.html").write_text(VIEWER.replace("__DATA__", json.dumps(data, separators=(",", ":"))), encoding="utf-8")
    print(f"{2 * n} clips -> {out / 'viewer.html'}  (key: {out / 'key.json'} — do not open before rating)")
    return out


def binom_two_sided(k: int, n: int) -> float:
    pk = [math.comb(n, i) * 0.5 ** n for i in range(n + 1)]
    return min(1.0, sum(p for p in pk if p <= pk[k] + 1e-15))


def score(a) -> dict:
    key = json.loads((Path(a.dir) / "key.json").read_text(encoding="utf-8"))
    ans = json.loads(Path(a.answers).read_text(encoding="utf-8"))["answers"]
    pairs = [(key["labels"][c], v) for c, v in ans.items() if c in key["labels"]]
    k = sum(1 for t, v in pairs if t == v)
    n = len(pairs)
    res = {"rated": n, "of": len(key["labels"]), "correct": k, "accuracy": round(k / n, 3) if n else None,
           "p_value_vs_chance": round(binom_two_sided(k, n), 4) if n else None,
           "bots_called_human": sum(1 for t, v in pairs if t == "bot" and v == "human"),
           "humans_called_bot": sum(1 for t, v in pairs if t == "human" and v == "bot"),
           "bots_source": key["bots_source"]}
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--humans", required=True, help="held-out demo_id in data/cache")
    e.add_argument("--bots", required=True, help="recording .jsonl or 'sim'")
    e.add_argument("--map", default="de_mirage")
    e.add_argument("--n", type=int, default=20)
    e.add_argument("--seed", type=int, default=1)
    s = sub.add_parser("score")
    s.add_argument("--dir", required=True)
    s.add_argument("--answers", required=True)
    a = ap.parse_args()
    export(a) if a.cmd == "export" else score(a)


if __name__ == "__main__":
    main()
