"""BrainRuntime: WorldState in -> BotCommands out.

Used both by the live plugin bridge and by the offline simulator, so the
exact same decision code runs in tests and in game.
"""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field

from ..core.types import BotCommand, Team, WorldState
from ..decision.agent import BotAgent
from ..decision.team import Assignment, TeamStrategist
from ..difficulty.levels import LEVELS, Level
from ..maps.knowledge import MapKnowledge
from ..memory.memory import OpponentModel, TeamComms
from ..perception.observation import ObservationBuilder, PerceptionConfig
from ..profiles.profile import Profile

log = logging.getLogger("phantom.runtime")


@dataclass
class BotSpec:
    slot: int
    profile: Profile
    level: Level


@dataclass
class RuntimeStats:
    updates: int = 0
    think_ms_total: float = 0.0
    think_ms_max: float = 0.0
    last_think_ms: float = 0.0
    hist: list[float] = field(default_factory=list)

    def add(self, ms: float) -> None:
        self.updates += 1
        self.think_ms_total += ms
        self.think_ms_max = max(self.think_ms_max, ms)
        self.last_think_ms = ms
        self.hist.append(ms)
        if len(self.hist) > 2000:
            self.hist = self.hist[-1000:]

    def summary(self) -> dict:
        h = sorted(self.hist)
        p = (lambda q: round(h[min(len(h) - 1, int(q * len(h)))], 3) if h else 0.0)
        return {
            "updates": self.updates,
            "mean_ms": round(self.think_ms_total / self.updates, 3) if self.updates else 0.0,
            "p50_ms": p(0.5), "p95_ms": p(0.95), "p99_ms": p(0.99),
            "max_ms": round(self.think_ms_max, 3),
        }


class BrainRuntime:
    def __init__(self, mk: MapKnowledge | None, seed: int = 0, perception: PerceptionConfig | None = None,
                 opponent: OpponentModel | None = None, policy_prior=None):
        self.mk = mk
        self.seed = seed
        self.rng = random.Random(seed)
        self.perception = ObservationBuilder(perception, seed=seed)
        self.agents: dict[int, BotAgent] = {}
        self.specs: dict[int, BotSpec] = {}
        self.strategists: dict[Team, TeamStrategist] = {}
        self.comms: dict[Team, TeamComms] = {Team.T: TeamComms(random.Random(seed + 1)),
                                            Team.CT: TeamComms(random.Random(seed + 2))}
        self.opponent = opponent or OpponentModel()
        self.prior = policy_prior
        self.stats = RuntimeStats()
        self._round = -1
        self._phase = ""
        self.controlled: set[int] = set()
        self.team_plans: dict[str, dict] = {}
        # Scenario modes give explicit per-bot directives instead of team plans.
        self.directives: dict[int, "Assignment"] = {}
        self.use_team_plans = True

    # --------------------------------------------------------------- config
    def set_bot(self, spec: BotSpec) -> None:
        self.specs[spec.slot] = spec
        self.agents[spec.slot] = BotAgent(spec.slot, spec.profile, spec.level,
                                          seed=self.seed * 1000 + spec.slot, policy_prior=self.prior)
        self.controlled.add(spec.slot)

    def remove_bot(self, slot: int) -> None:
        self.agents.pop(slot, None)
        self.specs.pop(slot, None)
        self.controlled.discard(slot)

    def _strategist(self, team: Team) -> TeamStrategist:
        if team not in self.strategists:
            lv = [s.level for s in self.specs.values()]
            temp = sum(l.temperature for l in lv) / len(lv) if lv else LEVELS["faceit10"].temperature
            coord = sum(l.coordination for l in lv) / len(lv) if lv else 0.7
            self.strategists[team] = TeamStrategist(team, random.Random(self.seed + int(team) * 77), temp, coord)
        return self.strategists[team]

    # ----------------------------------------------------------------- step
    def begin_attempt(self, directives: dict[int, "Assignment"]) -> None:
        """Start a new scenario attempt without a game round restart."""
        self.directives = dict(directives)
        if self.prior is not None:
            self.prior.reset()
        for slot, agent in self.agents.items():
            agent.on_round_start(self.directives.get(slot))

    def _on_round_start(self, world: WorldState) -> None:
        if self.prior is not None:
            self.prior.reset()
        if not self.use_team_plans:
            for s, agent in self.agents.items():
                agent.on_round_start(self.directives.get(s))
            return
        for team in (Team.T, Team.CT):
            members = {
                s: (p.pos, vars(self.agents[s].profile.style))
                for s, p in world.players.items()
                if s in self.agents and p.team == team and p.alive
            }
            if not members or self.mk is None or not self.mk.bombsites:
                for s in members:
                    self.agents[s].on_round_start(None)
                continue
            money = [world.players[s].money for s in members]
            econ = min(1.0, (sum(money) / len(money)) / 5000.0)
            sd = (world.round.score_t - world.round.score_ct) * (1 if team == Team.T else -1)
            side = "T" if team == Team.T else "CT"
            top = self.opponent.top(world.map_name, "T" if team == Team.CT else "CT")
            try:
                plan = self._strategist(team).new_round(self.mk, members, econ, sd, world.round.time_left, top)
            except Exception as e:  # never crash the round because of a plan
                log.warning("plan failed for %s: %s", side, e)
                plan = None
            self.team_plans[side] = {
                "name": plan.name if plan else "none",
                "site": plan.target_site if plan else "",
                "reasons": plan.reasons if plan else {},
            }
            for s in members:
                a = self.directives.get(s) or (plan.assignments.get(s) if plan else None)
                self.agents[s].on_round_start(a)

    def step(self, world: WorldState) -> list[BotCommand]:
        t0 = time.perf_counter()
        if world.round.number != self._round or (self._phase == "freeze" and world.round.phase == "live"):
            if world.round.phase == "live" or world.round.number != self._round:
                self._on_round_start(world)
            self._round = world.round.number
        self._phase = world.round.phase
        for ev in world.events:
            if ev.type == "player_death":
                v, a = ev.data.get("victim"), ev.data.get("attacker")
                if v in self.agents:
                    self.agents[v].on_death()
                if a in self.agents:
                    self.agents[a].on_kill()
                # opponent model: bots learn where the HUMAN plays.  Only the
                # victim's place is used when a bot killed the human (the
                # killer saw it); the attacker's place is NOT used — a bot
                # killed from behind never learned where the shot came from.
                p = world.players.get(v)
                if p is not None and not p.is_bot and a in self.agents and ev.data.get("victim_place"):
                    side = "T" if p.team == Team.T else "CT"
                    self.opponent.observe(world.map_name, side, ev.data.get("victim_place"))

        cmds: list[BotCommand] = []
        delivered = {t: c.deliver(world.time) for t, c in self.comms.items()}
        for slot, agent in self.agents.items():
            p = world.players.get(slot)
            if p is None or not p.alive:
                continue
            for _from, enemy, pos, t in delivered.get(p.team, []):
                if _from != slot:
                    agent.mem.receive_callout(enemy, pos, t)
            obs = self.perception.build(world, slot)
            if self.mk is not None:
                for e in obs.seen:  # sightings of the human, by this bot's own eyes
                    q = world.players.get(e.slot)
                    if q is not None and not q.is_bot:
                        self.opponent.observe(world.map_name, "T" if q.team == Team.T else "CT",
                                              self.mk.place_of(e.pos), w=1.0 / 32.0)
            cmds.append(agent.think(obs, self.mk, self.comms.get(p.team)))
        self.stats.add((time.perf_counter() - t0) * 1000.0)
        return cmds

    def debug_view(self) -> dict:
        return {
            "plans": self.team_plans,
            "bots": {
                s: {"state": a.state, "profile": a.base_profile.id, "level": a.level.id,
                    "attention": round(a.cog.attention, 3), "confidence": round(a.cog.confidence, 3),
                    "reasons": a.debug.reasons}
                for s, a in self.agents.items()
            },
            "perf": self.stats.summary(),
        }
