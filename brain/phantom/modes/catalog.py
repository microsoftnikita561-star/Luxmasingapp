"""The ten training modes."""
from __future__ import annotations

import json
from pathlib import Path

from ..core.geometry import Vec3
from ..core.types import Team
from ..decision.team import Assignment
from .base import AttemptSpec, ModeContext, Placement, loadout

PRACTICE_CVARS = [
    "mp_warmup_end", "mp_freezetime 0", "mp_roundtime 60", "mp_roundtime_defuse 60",
    "mp_ignore_round_win_conditions 1", "mp_respawn_on_death_t 0", "mp_respawn_on_death_ct 0",
    "mp_buytime 0", "mp_autoteambalance 0", "mp_limitteams 0", "bot_quota_mode normal",
    "bot_join_after_player 0", "mp_death_drop_gun 0", "sv_infinite_ammo 2",
]
ROUND_CVARS = [
    "mp_warmup_end", "mp_freezetime 2", "mp_ignore_round_win_conditions 0", "mp_respawn_on_death_t 0",
    "mp_respawn_on_death_ct 0", "mp_autoteambalance 0", "mp_limitteams 0", "bot_quota_mode normal",
    "bot_join_after_player 0", "mp_buytime 0", "sv_infinite_ammo 0", "mp_death_drop_gun 1",
]
MATCH_CVARS = [
    "mp_warmup_end", "mp_freezetime 15", "mp_roundtime 1.92", "mp_roundtime_defuse 1.92", "mp_buytime 20",
    "mp_maxrounds 24", "mp_halftime 1", "mp_startmoney 800", "mp_maxmoney 16000",
    "mp_ignore_round_win_conditions 0", "mp_autoteambalance 0", "mp_limitteams 0", "bot_quota_mode normal",
    "bot_join_after_player 0", "sv_infinite_ammo 0", "mp_death_drop_gun 1", "mp_overtime_enable 1",
]

FORMATS = {"1v1": (1, 1), "1v2": (1, 2), "1v3": (1, 3), "2v2": (2, 2), "2v3": (2, 3), "3v3": (3, 3), "5v5": (5, 5)}


class Mode:
    id = ""
    name_ru = ""
    name_en = ""
    round_based = False
    description_ru = ""
    description_en = ""
    params: dict = {}

    def cvars(self) -> list[str]:
        return list(ROUND_CVARS if self.round_based else PRACTICE_CVARS)

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        raise NotImplementedError

    def info(self) -> dict:
        return {"id": self.id, "name_ru": self.name_ru, "name_en": self.name_en, "round_based": self.round_based,
                "description_ru": self.description_ru, "description_en": self.description_en, "params": self.params}


def _need(x, what: str):
    if x is None:
        raise RuntimeError(f"map data insufficient: {what}")
    return x


# ------------------------------------------------------------------ 1. duels
class RealisticDuels(Mode):
    id = "duels"
    name_ru, name_en = "Реалистичные дуэли", "Realistic Duels"
    description_ru = "Короткие дуэли 1v1 на разных участках карты; соперник выбирает позицию, тайминг и стиль сам."
    description_en = "Short 1v1 duels across the map; the opponent picks its own spot, timing and style."
    params = {"zone": "place name or empty for random", "weapon": "rifle|awp|pistol|deagle", "user_side": "T|CT|random"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        g = ctx.place_graph()
        zone = ctx.settings.get("zone") or ctx.rng.choice(sorted(g))
        neigh = sorted(g.get(zone, set()))
        if not neigh:
            raise RuntimeError(f"place {zone} has no neighbours")
        other = ctx.rng.choice(neigh)
        side = ctx.settings.get("user_side", "random")
        user_team = (Team.T if ctx.rng.random() < 0.5 else Team.CT) if side == "random" else Team[side]
        bot_team = user_team.enemy
        u = _need(ctx.spot(zone), f"spot in {zone}")
        b = _need(ctx.spot(other, [u], 400.0, near=u), f"spot in {other}")
        kind = ctx.settings.get("weapon", "rifle")
        prof = ctx.profile()
        # the bot either holds, or takes the fight after a random delay (its own choice via style)
        peek = ctx.rng.random() < 0.5
        directive = Assignment(slot=-1, role="duelist", waypoints=[zone] if peek else [other],
                               final_place=zone if peek else other, final_pos=u if peek else b,
                               hold_place=zone, go_time=999.0, hold_pos_look=Vec3(u.x, u.y, u.z + 64),
                               start_delay=ctx.rng.uniform(0.0, 3.5) if peek else 0.0)
        return AttemptSpec(
            mode=self.id, scenario=f"duel:{zone}<-{other}", zone=zone, user_team=user_team,
            placements=[Placement("user", user_team, u, Vec3(b.x, b.y, b.z + 64), loadout(user_team, ctx.rng, kind)),
                        Placement("bot0", bot_team, b, Vec3(u.x, u.y, u.z + 64), loadout(bot_team, ctx.rng, kind), profile=prof)],
            directives={"bot0": directive}, time_limit=25.0, cvars=self.cvars(),
            notes={"bot_intent": "peek" if peek else "hold"},
        )


# ---------------------------------------------------------------- 2. prefire
class DynamicPrefire(Mode):
    id = "prefire"
    name_ru, name_en = "Динамический префайр", "Dynamic Prefire"
    description_ru = "Популярные позиции защиты у точки (по статистике демок). Боты меняют позиции и появляются в разное время."
    description_en = "Popular defensive spots near a site (from demo stats). Bots shift and appear at different times."
    params = {"site": "A|B|random", "bots": "1-5"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        sites = sorted(ctx.mk.bombsites)
        site = (ctx.settings.get("site") if ctx.settings.get("site") not in (None, "", "random") else None) or ctx.rng.choice(sites)
        n = int(ctx.settings.get("bots", ctx.rng.randint(2, 4)))
        places = ctx.site_places(site)
        # rank defensive spots by CT popularity from demos
        weighted = sorted(places, key=lambda p: -(ctx.mk.place_weight("CT", p) + 0.02 * ctx.rng.random()))
        # user starts in the T-side approach place furthest from the site among neighbours
        g = ctx.place_graph()
        approach = [p for p in g.get(f"Bombsite{site}", set()) if ctx.mk.place_weight("T", p) >= ctx.mk.place_weight("CT", p)]
        start = ctx.rng.choice(approach or sorted(g.get(f"Bombsite{site}", set())) or places)
        u = _need(ctx.spot(start), f"spot in {start}")
        taken = [u]
        pls = [Placement("user", Team.T, u, ctx.mk.bombsite_center(site), loadout(Team.T, ctx.rng))]
        dirs = {}
        for i in range(n):
            place = weighted[i % len(weighted)]
            if place == start:
                place = weighted[(i + 1) % len(weighted)]
            p = ctx.spot(place, taken, 200.0)
            if p is None:
                continue
            taken.append(p)
            role = f"bot{i}"
            pls.append(Placement(role, Team.CT, p, Vec3(u.x, u.y, u.z + 64), loadout(Team.CT, ctx.rng), profile=ctx.profile()))
            # some bots relocate to a second spot after a delay -> different timing every attempt
            alt = ctx.spot(place, taken, 96.0)
            moves = ctx.rng.random() < 0.5 and alt is not None
            dirs[role] = Assignment(slot=-1, role="anchor", waypoints=[place], final_place=place,
                                    final_pos=alt if moves else p, hold_place=start, go_time=999.0,
                                    hold_pos_look=Vec3(u.x, u.y, u.z + 64),
                                    start_delay=ctx.rng.uniform(0.5, 6.0) if moves else 0.0)
        return AttemptSpec(self.id, f"prefire:{site}:{start}", f"Bombsite{site}", Team.T, pls, dirs, time_limit=40.0,
                           cvars=self.cvars())


# ------------------------------------------------------------------- 3. peek
class PeekTraining(Mode):
    id = "peek"
    name_ru, name_en = "Тренировка пиков", "Peek Training"
    description_ru = "Вы держите угол; бот выходит из популярной позиции с разной задержкой и манерой пика. Можно повторять одно упражнение (seed)."
    description_en = "You hold an angle; a bot peeks from a popular spot with varied delay and style. Repeat an exercise by seed."
    params = {"zone": "place you hold", "seed": "integer to repeat an exercise", "delay_max": "seconds"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        if "seed" in ctx.settings and ctx.settings["seed"] not in ("", None):
            ctx.rng.seed(int(ctx.settings["seed"]))
        g = ctx.place_graph()
        zone = ctx.settings.get("zone") or ctx.rng.choice(sorted(g))
        neigh = sorted(g.get(zone, set()))
        if not neigh:
            raise RuntimeError(f"place {zone} has no neighbours")
        src = max(neigh, key=lambda p: ctx.mk.place_weight("T", p) + ctx.mk.place_weight("CT", p) + 0.05 * ctx.rng.random())
        u = _need(ctx.spot(zone), f"spot in {zone}")
        hide = _need(ctx.spot(src, [u], 500.0), f"spot in {src}")
        peek_to = ctx.spot(zone, [u], 250.0, near=hide) or u
        delay = ctx.rng.uniform(0.3, float(ctx.settings.get("delay_max", 5.0)))
        prof = ctx.profile()
        user_team = Team.CT if ctx.rng.random() < 0.5 else Team.T
        d = Assignment(slot=-1, role="peeker", waypoints=[zone], final_place=zone, final_pos=peek_to,
                       hold_place=zone, go_time=999.0, hold_pos_look=Vec3(u.x, u.y, u.z + 64), start_delay=delay)
        return AttemptSpec(self.id, f"peek:{src}->{zone}", zone, user_team,
                           [Placement("user", user_team, u, Vec3(hide.x, hide.y, hide.z + 64), loadout(user_team, ctx.rng)),
                            Placement("bot0", user_team.enemy, hide, Vec3(u.x, u.y, u.z + 64), loadout(user_team.enemy, ctx.rng), profile=prof)],
                           {"bot0": d}, time_limit=15.0, cvars=self.cvars(), notes={"delay": round(delay, 2), "seed": ctx.settings.get("seed")})


# ----------------------------------------------------------------- 4. retake
class Retake(Mode):
    id = "retake"
    name_ru, name_en = "Ретейк", "Retake"
    round_based = True
    description_ru = "Возврат точки после установки бомбы. Форматы 1v1 … 5v5."
    description_en = "Retake a site after the plant. Formats 1v1 … 5v5."
    params = {"format": "|".join(FORMATS), "site": "A|B|random"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        fmt = ctx.settings.get("format", "1v2")
        n_ct, n_t = FORMATS[fmt]
        site = (ctx.settings.get("site") if ctx.settings.get("site") not in (None, "", "random") else None) or ctx.rng.choice(sorted(ctx.mk.bombsites))
        sp = ctx.site_places(site)
        g = ctx.place_graph()
        # CTs come from the CT-popular neighbours of the site, Ts hold in/around it
        ct_from = sorted(g.get(f"Bombsite{site}", set()), key=lambda p: -ctx.mk.place_weight("CT", p)) or sp
        taken: list[Vec3] = []
        pls = []
        center = ctx.mk.bombsite_center(site)
        for i in range(n_ct):
            place = ct_from[i % len(ct_from)]
            p = _need(ctx.spot(place, taken, 150.0), f"spot in {place}")
            taken.append(p)
            role = "user" if i == 0 else f"mate{i}"
            pls.append(Placement(role, Team.CT, p, center, loadout(Team.CT, ctx.rng) + ["item_defuser"],
                                 profile=None if role == "user" else ctx.profile()))
        dirs = {}
        for j in range(n_t):
            place = sp[j % len(sp)] if j else f"Bombsite{site}"
            p = _need(ctx.spot(place, taken, 150.0), f"spot in {place}")
            taken.append(p)
            role = f"bot{j}"
            pls.append(Placement(role, Team.T, p, None, loadout(Team.T, ctx.rng) + (["weapon_c4"] if j == 0 else []),
                                 profile=ctx.profile()))
            dirs[role] = Assignment(slot=-1, role="post_plant", waypoints=[place], final_place=place, final_pos=p,
                                    hold_place=ct_from[j % len(ct_from)], go_time=999.0)
        for i in range(1, n_ct):
            dirs[f"mate{i}"] = Assignment(slot=-1, role="retaker", waypoints=[f"Bombsite{site}"], final_place=f"Bombsite{site}",
                                          final_pos=center, hold_place=f"Bombsite{site}", go_time=999.0)
        return AttemptSpec(self.id, f"retake:{fmt}:{site}", f"Bombsite{site}", Team.CT, pls, dirs, time_limit=60.0,
                           round_based=True, cvars=self.cvars() + ["mp_roundtime 1.0", "mp_roundtime_defuse 1.0"],
                           plant=site, notes={"format": fmt})


# ------------------------------------------------------------------ 5. clutch
class Clutch(Mode):
    id = "clutch"
    name_ru, name_en = "Клатч", "Clutch"
    round_based = True
    description_ru = "Случайные концовки раунда: 1vN, разное время, здоровье и положение бомбы."
    description_en = "Random end-of-round situations: 1vN, varying time, health and bomb state."
    params = {"max_enemies": "1-4"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        n = ctx.rng.randint(1, int(ctx.settings.get("max_enemies", 3)))
        user_team = Team.T if ctx.rng.random() < 0.5 else Team.CT
        mine = "T" if user_team == Team.T else "CT"
        theirs = "CT" if mine == "T" else "T"
        up = ctx.popular(mine, 1)[0]
        u = _need(ctx.spot(up), f"spot in {up}")
        taken = [u]
        hp = ctx.rng.choice([100, 100, 76, 54, 32])
        pls = [Placement("user", user_team, u, None, loadout(user_team, ctx.rng), hp=hp)]
        dirs = {}
        for j, place in enumerate(ctx.popular(theirs, n, exclude={up})):
            p = ctx.spot(place, taken, 600.0)
            if p is None:
                continue
            taken.append(p)
            role = f"bot{j}"
            pls.append(Placement(role, user_team.enemy, p, None, loadout(user_team.enemy, ctx.rng),
                                 hp=ctx.rng.choice([100, 100, 81, 45]), profile=ctx.profile()))
        planted = ctx.rng.random() < 0.5
        site = ctx.rng.choice(sorted(ctx.mk.bombsites))
        if planted:
            # give the bomb to a terrorist (user or bot) standing nearest the site
            ts = [p for p in pls if p.team == Team.T]
            carrier = min(ts, key=lambda p: p.pos.dist(ctx.mk.bombsite_center(site)))
            carrier.weapons = carrier.weapons + ["weapon_c4"]
        rt = round(ctx.rng.uniform(0.5, 1.2), 2)
        return AttemptSpec(self.id, f"clutch:1v{n}", up, user_team, pls, dirs, time_limit=rt * 60 + 45, round_based=True,
                           team_plans=True, cvars=self.cvars() + [f"mp_roundtime {rt}", f"mp_roundtime_defuse {rt}"],
                           plant=site if planted and any(p.team == Team.T and p.role != "user" and "weapon_c4" in p.weapons for p in pls) else None,
                           notes={"hp": hp, "planted_by_bot": planted})


# ------------------------------------------------------------ 6. site defense
class SiteDefense(Mode):
    id = "site_defense"
    name_ru, name_en = "Защита точки", "Site Defense"
    round_based = True
    description_ru = "Вы защищаете точку против координированного захода 3–5 ботов."
    description_en = "Defend a site against a coordinated 3–5 bot execute."
    params = {"site": "A|B|random", "attackers": "3-5", "teammates": "0-2"}

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        site = (ctx.settings.get("site") if ctx.settings.get("site") not in (None, "", "random") else None) or ctx.rng.choice(sorted(ctx.mk.bombsites))
        n_t = int(ctx.settings.get("attackers", ctx.rng.randint(3, 5)))
        n_m = int(ctx.settings.get("teammates", 0))
        sp = ctx.site_places(site)
        taken: list[Vec3] = []
        pls = []
        u = _need(ctx.spot(ctx.rng.choice(sp), taken), "site spot")
        taken.append(u)
        pls.append(Placement("user", Team.CT, u, None, loadout(Team.CT, ctx.rng)))
        dirs = {}
        for i in range(n_m):
            p = ctx.spot(ctx.rng.choice(sp), taken, 200.0)
            if p is None:
                continue
            taken.append(p)
            pls.append(Placement(f"mate{i}", Team.CT, p, None, loadout(Team.CT, ctx.rng), profile=ctx.profile()))
        spawns = ctx.mk.spawns_t or [a.center for a in ctx.mk.areas_in_place("TSpawn")]
        for j in range(n_t):
            p = spawns[j % len(spawns)]
            pls.append(Placement(f"bot{j}", Team.T, p, None, loadout(Team.T, ctx.rng) + (["weapon_c4"] if j == 0 else []),
                                 profile=ctx.profile()))
        return AttemptSpec(self.id, f"site_defense:{site}:{n_t}v{1 + n_m}", f"Bombsite{site}", Team.CT, pls, dirs,
                           time_limit=115.0 + 45.0, round_based=True, team_plans=True,
                           cvars=self.cvars() + ["mp_roundtime 1.92", "mp_roundtime_defuse 1.92"],
                           notes={"forced_plan": f"execute_{site}"})


# -------------------------------------------------------------- 7. full match
class FullMatch(Mode):
    id = "full_match"
    name_ru, name_en = "Полный матч", "Full Match"
    round_based = True
    description_ru = "Соревновательный матч 5v5: вы и 4 AI-напарника против 5 AI-соперников. Экономика, смена сторон."
    description_en = "Competitive 5v5: you and 4 AI teammates vs 5 AI opponents. Economy and side switch."
    params = {"user_side": "T|CT", "maxrounds": "24"}

    def cvars(self) -> list[str]:
        return list(MATCH_CVARS)

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        side = Team[ctx.settings.get("user_side", "CT")]
        pls = [Placement("user", side, Vec3(), None, [])]
        for i in range(4):
            pls.append(Placement(f"mate{i}", side, Vec3(), None, [], profile=ctx.profile()))
        for j in range(5):
            pls.append(Placement(f"bot{j}", side.enemy, Vec3(), None, [], profile=ctx.profile()))
        return AttemptSpec(self.id, "full_match", "", side, pls, {}, time_limit=10_000.0, round_based=True,
                           team_plans=True, cvars=self.cvars() + [f"mp_maxrounds {int(ctx.settings.get('maxrounds', 24))}", "mp_restartgame 1"],
                           notes={"native_spawns": True, "native_economy": True})


# ------------------------------------------------------- 8. pro demo challenge
class ProDemoChallenge(Mode):
    id = "demo_challenge"
    name_ru, name_en = "Pro Demo Challenge", "Pro Demo Challenge"
    round_based = True
    description_ru = ("Раунд из реальной демки: вы занимаете место игрока, остальные начинают по записи и "
                      "переходят к самостоятельным решениям, когда ситуация расходится с записью.")
    description_en = ("A round from a real demo: take a player's place; others start on the recorded route and "
                      "switch to autonomous decisions once the situation diverges.")
    params = {"demo_id": "from demo list", "round": "round number", "player": "steamid to replace"}

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = data_dir

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        from ..ml.rounds import load_round

        rnd = load_round(Path(ctx.settings["cache_dir"]), ctx.settings["demo_id"], int(ctx.settings["round"]))
        if rnd["map"] != ctx.mk.map_name:
            raise RuntimeError(f"demo map {rnd['map']} != current map {ctx.mk.map_name}")
        me = str(ctx.settings.get("player") or rnd["players"][0]["steamid"])
        pls, dirs = [], {}
        k = 0
        user_team = Team.CT
        for p in rnd["players"]:
            team = Team(p["team"])
            start = Vec3.of(p["start"])
            weapons = [w for w in p.get("weapons_internal", []) if w] or loadout(team, ctx.rng)
            if p["steamid"] == me:
                user_team = team
                pls.append(Placement("user", team, start, None, weapons, hp=p.get("hp", 100)))
                continue
            role = f"bot{k}"
            k += 1
            pls.append(Placement(role, team, start, None, weapons, hp=p.get("hp", 100), profile=ctx.profile()))
            route = [(t, Vec3.of(x)) for t, x in p["route"]]
            last = route[-1][1] if route else start
            dirs[role] = Assignment(slot=-1, role="replay", waypoints=[], final_place=p.get("end_place", ""),
                                    final_pos=last, hold_place=p.get("end_place", ""), go_time=999.0, route=route)
        return AttemptSpec(self.id, f"demo:{ctx.settings['demo_id']}:r{ctx.settings['round']}", "", user_team, pls, dirs,
                           time_limit=rnd.get("duration", 115.0) + 40.0, round_based=True,
                           cvars=self.cvars() + ["mp_roundtime 1.92", "mp_roundtime_defuse 1.92"],
                           notes={"replaced": me, "source": rnd.get("source", "")})


# ---------------------------------------------------------- 9. adaptive
class AdaptiveTraining(Mode):
    id = "adaptive"
    name_ru, name_en = "Адаптивная тренировка", "Adaptive Training"
    description_ru = "Система находит слабые места по вашей статистике и сама подбирает следующее упражнение и сложность."
    description_en = "Finds weak spots in your stats and picks the next exercise and difficulty automatically."

    def __init__(self, modes: dict[str, Mode], recommender):
        self.modes = modes
        self.recommender = recommender

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        recs = self.recommender()
        pick = recs[0] if recs else {"mode": "duels", "zone": ""}
        mode = self.modes.get(pick["mode"], self.modes["duels"])
        if mode.round_based:  # adaptive stays in quick, non-round exercises
            mode = self.modes["duels"]
        sub = ModeContext(ctx.mk, ctx.rng, ctx.profiles, {**ctx.settings, "zone": pick.get("zone") or ctx.settings.get("zone")})
        spec = mode.next_attempt(sub)
        spec.notes["adaptive_reason"] = {k: v for k, v in pick.items() if k.startswith("reason")}
        spec.notes["adaptive_mode"] = mode.id
        return spec


# ------------------------------------------------------------- 10. custom
class CustomScenario(Mode):
    id = "custom"
    name_ru, name_en = "Свой сценарий", "Custom Scenario"
    description_ru = "Сценарии из редактора: позиции по названию места или по координатам, снятым в игре (!ph mark)."
    description_en = "Editor scenarios: positions by place name or by coordinates captured in game (!ph mark)."
    params = {"scenario": "file name in scenarios/"}

    def __init__(self, root: Path):
        self.root = Path(root)

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.root.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                out.append({"file": f.name, "name": d.get("name", f.stem), "map": d.get("map", ""), "players": len(d.get("players", []))})
            except Exception as e:
                out.append({"file": f.name, "error": str(e)})
        return out

    @staticmethod
    def validate(d: dict) -> None:
        if not d.get("map"):
            raise ValueError("scenario needs 'map'")
        players = d.get("players", [])
        if sum(1 for p in players if p.get("role") == "user") != 1:
            raise ValueError("exactly one player with role 'user' is required")
        for p in players:
            if p.get("team") not in ("T", "CT"):
                raise ValueError("team must be T or CT")
            if not (p.get("place") or p.get("pos")):
                raise ValueError("each player needs 'place' or 'pos'")

    def next_attempt(self, ctx: ModeContext) -> AttemptSpec:
        name = ctx.settings.get("scenario")
        d = json.loads((self.root / name).read_text(encoding="utf-8"))
        self.validate(d)
        if d["map"] != ctx.mk.map_name:
            raise RuntimeError(f"scenario is for {d['map']}, current map is {ctx.mk.map_name}")
        pls, dirs, taken = [], {}, []
        user_team = Team.CT
        k = 0
        for p in d["players"]:
            team = Team[p["team"]]
            pos = Vec3.of(p["pos"]) if p.get("pos") else _need(ctx.spot(p["place"], taken), f"spot in {p['place']}")
            taken.append(pos)
            look = Vec3.of(p["look_at"]) if p.get("look_at") else None
            weapons = p.get("weapons") or loadout(team, ctx.rng)
            if p.get("role") == "user":
                user_team = team
                pls.append(Placement("user", team, pos, look, weapons, hp=p.get("hp", 100)))
                continue
            role = f"bot{k}"
            k += 1
            pls.append(Placement(role, team, pos, look, weapons, hp=p.get("hp", 100), profile=p.get("profile") or ctx.profile()))
            if p.get("goal_place") or p.get("goal_pos"):
                gp = Vec3.of(p["goal_pos"]) if p.get("goal_pos") else ctx.spot(p["goal_place"], taken)
                dirs[role] = Assignment(slot=-1, role="custom", waypoints=[p.get("goal_place", "")],
                                        final_place=p.get("goal_place", ""), final_pos=gp, hold_place=p.get("goal_place", ""),
                                        go_time=999.0, start_delay=float(p.get("delay", 0.0)))
        return AttemptSpec(self.id, f"custom:{d.get('name', name)}", d.get("zone", ""), user_team, pls, dirs,
                           time_limit=float(d.get("time_limit", 30.0)), round_based=bool(d.get("round_based", False)),
                           cvars=(ROUND_CVARS if d.get("round_based") else PRACTICE_CVARS) + list(d.get("cvars", [])))


def build_modes(scenarios_dir: Path, recommender) -> dict[str, Mode]:
    modes: dict[str, Mode] = {m.id: m for m in [RealisticDuels(), DynamicPrefire(), PeekTraining(), Retake(), Clutch(),
                                                 SiteDefense(), FullMatch(), ProDemoChallenge()]}
    modes["adaptive"] = AdaptiveTraining(modes, recommender)
    modes["custom"] = CustomScenario(scenarios_dir)
    return modes
