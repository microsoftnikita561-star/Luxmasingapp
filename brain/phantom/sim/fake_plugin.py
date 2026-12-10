"""Plugin emulator for end-to-end tests of the brain process (TEST HARNESS).

Speaks the same newline-JSON bridge protocol as PhantomAI.Plugin, but the
"server" is SimWorld on a real nav mesh.  It executes scenario ops the way
the plugin does (add_bot, team, respawn, teleport, give, set_health,
mp_restartgame ...) and applies brain commands to the simulated bots.

The "user" is a scripted dummy (slot 0) that turns to a visible enemy after
a fixed delay and shoots.  It exists only so attempts can end; it is not a
model of a human and its numbers mean nothing about real play.

    python -m phantom.sim.fake_plugin --map de_mirage --seconds 60
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time

from ..core.geometry import angles_to
from ..core.types import BotCommand, GameEvent, PlayerState, Team, Vec3
from ..maps.knowledge import MapKnowledge
from ..util.config import load_config
from .world import DT, SimPlayer, SimWorld

GUNS = ("weapon_ak47", "weapon_m4a1", "weapon_m4a1_silencer", "weapon_awp", "weapon_galilar", "weapon_famas",
        "weapon_deagle", "weapon_usp_silencer", "weapon_glock")


class FakePlugin:
    def __init__(self, mk: MapKnowledge, user_team: Team = Team.CT, user_delay: float = 0.35, seed: int = 0):
        self.w = SimWorld(mk, seed=seed)
        self.w.round.number = 1
        self.w.round.phase = "live"
        self.w.add_player(0, "user", user_team, is_bot=False)
        self.w.players[0].state.pos = self.w.spawn_points(user_team)[0]
        self.next_slot = 1
        self.round_based = False
        self.restart_at = 0.0
        self.user_delay = user_delay
        self._user_seen: dict[int, float] = {}
        self.cmds: dict[int, BotCommand] = {}
        self.log: list[dict] = []
        self.counters = {"snapshots": 0, "commands": 0, "scenario_ops": 0, "round_end": 0}
        self.pending_events: list[GameEvent] = []

    # ------------------------------------------------------------ scenario
    def op(self, a: dict) -> str:
        w = self.w
        self.counters["scenario_ops"] += 1
        k = a["op"]
        p = w.players.get(int(a["slot"])) if "slot" in a else None
        if k == "kick_bots":
            for s in [s for s, q in w.players.items() if q.state.is_bot]:
                del w.players[s]
        elif k == "add_bot":
            s = self.next_slot
            self.next_slot += 1
            w.add_player(s, f"BOT {s}", Team[a.get("team", "T")])
            w.players[s].state.pos = w.spawn_points(Team[a.get("team", "T")])[0]
        elif k == "team" and p:
            p.state.team = Team[a["team"]]
        elif k == "respawn" and p:
            p.state.alive, p.state.health = True, 100
        elif k == "teleport" and p:
            p.state.pos = Vec3.of(a["pos"])
            p.state.vel = Vec3()
            if a.get("angles"):
                p.state.pitch, p.state.yaw = float(a["angles"][0]), float(a["angles"][1])
            p.state.place = w.mk.place_of(p.state.pos)
            p.state.alive = True
        elif k == "give" and p:
            guns = [i for i in a.get("items", []) if i in GUNS]
            if guns:
                p.state.weapon, p.state.clip, p.state.reserve = guns[0], 30, 90
            p.state.weapons = list(a.get("items", []))
            if "weapon_c4" in p.state.weapons:
                p.state.has_bomb = True
                w.round.bomb_state = "carried"
        elif k == "set_health" and p:
            p.state.health = int(a.get("hp", 100))
            p.state.armor = int(a.get("armor", 0))
            p.state.alive = p.state.health > 0
        elif k == "exec" and a.get("cmd", "").startswith("mp_restartgame"):
            self.round_based = True
            self.restart_at = time.time() + 1.0
        elif k == "strip" and p:
            p.state.has_bomb = False
            p.state.weapons = []
        elif k in ("exec", "msg", "freeze", "set_money", "change_map", "end_round"):
            pass
        else:
            return f"unsupported op {k}"
        return ""

    # ----------------------------------------------------------------- user
    def user_cmd(self) -> BotCommand:
        st = self.w.players[0].state
        c = BotCommand(0, move_speed="stop")
        if not st.alive:
            return c
        now = self.w.t
        vis = self.w.visibility()
        targets = [s for (o, s), m in vis.items() if o == 0 and m]
        for s in list(self._user_seen):
            if s not in targets:
                del self._user_seen[s]
        for s in targets:
            self._user_seen.setdefault(s, now)
        ready = [s for s in targets if now - self._user_seen[s] >= self.user_delay]
        if ready:
            tgt = self.w.players[ready[0]].state
            c.pitch, c.yaw = angles_to(st.eye, Vec3(tgt.pos.x, tgt.pos.y, tgt.pos.z + tgt.eye_height * 0.75))
            c.fire = True
        return c

    # ----------------------------------------------------------------- loop
    def snapshot(self) -> dict:
        ws = self.w.snapshot()
        ws.events = list(ws.events) + self.pending_events
        self.pending_events = []
        return ws.to_json()

    def step(self) -> dict | None:
        w = self.w
        if self.restart_at and time.time() >= self.restart_at:
            self.restart_at = 0.0
            if any(p.state.team == Team.T for p in w.players.values()):
                w.start_round()
        cmds = [self.user_cmd()] + [c for s, c in self.cmds.items() if s in w.players]
        w.apply(cmds)
        res = w.advance()
        if res is not None:
            if self.round_based:
                self.counters["round_end"] += 1
                ev = GameEvent("round_end", w.tick, {"winner": int(res.winner), "reason": res.reason})
                self.pending_events.append(ev)
                self.restart_at = time.time() + 2.0
                return {"type": "round_end", "winner": int(res.winner), "reason": res.reason}
            w.round.phase = "live"  # practice: game round never ends (mp_ignore_round_win_conditions)
            w._round_start_t = w.t
        return None


async def run(host: str, port: int, mk: MapKnowledge, seconds: float, mode: str | None, api: str | None) -> dict:
    fp = FakePlugin(mk)
    reader, writer = await asyncio.open_connection(host, port)

    def send(m: dict) -> None:
        writer.write((json.dumps(m) + "\n").encode())

    send({"type": "hello", "map": mk.map_name, "driver": "sim", "plugin_version": "fake"})

    async def rx():
        while True:
            line = await reader.readline()
            if not line:
                return
            m = json.loads(line)
            t = m.get("type")
            if t == "commands":
                fp.counters["commands"] += 1
                fp.cmds = {int(b["slot"]): BotCommand.from_json(b) for b in m["bots"]}
            elif t == "scenario":
                errs = [e for e in (fp.op(a) for a in m["actions"]) if e]
                send({"type": "scenario_result", "id": m.get("id"), "ok": not errs, "errors": errs})
            elif t == "release":
                fp.cmds = {}
            elif t == "ping":
                send({"type": "pong", "t": m["t"]})

    task = asyncio.create_task(rx())
    t_end = time.time() + seconds
    while time.time() < t_end and not task.done():
        t0 = time.time()
        extra = fp.step()
        if extra:
            send(extra)
        fp.counters["snapshots"] += 1
        send(fp.snapshot())
        await writer.drain()
        await asyncio.sleep(max(0.0, DT - (time.time() - t0)))
    writer.close()
    return fp.counters


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="de_mirage")
    ap.add_argument("--seconds", type=float, default=60)
    a = ap.parse_args()
    cfg = load_config()
    mk = MapKnowledge.load(cfg.maps_dir / a.map / "nav.json")
    print(asyncio.run(run(cfg.bridge_host, cfg.bridge_port, mk, a.seconds, None, None)))


if __name__ == "__main__":
    main()
