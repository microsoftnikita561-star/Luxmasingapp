import random
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
ROOT = BRAIN.parent
sys.path.insert(0, str(BRAIN))

from phantom.core.types import PlayerState, RoundInfo, Team, Vec3, WorldState  # noqa: E402
from phantom.maps.knowledge import MapKnowledge  # noqa: E402
from phantom.profiles.profile import ProfileStore  # noqa: E402


@pytest.fixture(scope="session")
def mirage() -> MapKnowledge:
    return MapKnowledge.load(ROOT / "maps" / "de_mirage" / "nav.json")


@pytest.fixture(scope="session")
def profiles() -> ProfileStore:
    return ProfileStore(ROOT / "profiles")


def player(slot, team, pos, yaw=0.0, is_bot=True, **kw) -> PlayerState:
    return PlayerState(slot=slot, name=f"p{slot}", is_bot=is_bot, team=team, alive=True, pos=pos, yaw=yaw,
                       health=100, armor=100, weapon="weapon_ak47", clip=30, reserve=90, **kw)


def world(players, vis=None, smokes=None, events=None, t=10.0, tick=640, number=1) -> WorldState:
    return WorldState(tick=tick, time=t, map_name="de_mirage", round=RoundInfo(phase="live", time_left=90.0, number=number),
                      players={p.slot: p for p in players}, visibility=vis or {}, smokes=smokes or [], events=events or [])
