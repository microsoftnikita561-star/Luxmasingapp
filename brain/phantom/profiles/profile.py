"""Bot player profiles.

A profile bundles every per-player parameter: motor (aim), reaction,
cognition and play-style preferences.  Each profile declares its provenance:

* ``experimental`` — hand-made archetype (Entry, Anchor, Lurker ...).  Numbers
  are design choices, NOT measurements of anybody.
* ``demo_derived`` — every overridden number was estimated from demos by
  ``phantom.ml.profile_fit``; the profile stores the demo hashes, the player
  identity used for matching and sample counts.
* ``template`` — a named reference (e.g. a pro player) that has *not* been
  fitted yet.  Templates carry neutral defaults and are flagged in the UI;
  we never attribute invented characteristics to real people.
* ``blend`` — weighted mix of other profiles.
"""
from __future__ import annotations

import json
import dataclasses
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from ..humanize.aim import AimParams
from ..humanize.state import CognitionParams, ReactionParams

PROVENANCES = ("experimental", "demo_derived", "template", "blend")


@dataclass
class StyleParams:
    aggression: float = 0.5  # 0 passive .. 1 aggressive (peek/push tendency)
    risk: float = 0.5  # willingness to take low-probability duels
    tempo: float = 0.5  # how early in the round the player commits
    reposition_rate: float = 0.3  # repositions per minute of holding
    teamplay: float = 0.6  # trade/support weighting
    lurk: float = 0.2  # preference to play away from team
    awp_preference: float = 0.1
    jiggle_peek: float = 0.4  # probability of info-jiggle before a wide peek
    wide_peek: float = 0.4  # wide swing vs. tight shoulder peek
    counter_strafe: float = 0.85  # how reliably they stop before shooting
    crouch_spray: float = 0.25
    walk_near_enemy: float = 0.6  # shift-walk when enemy contact likely
    preferred_places: dict[str, float] = field(default_factory=dict)  # per map place name weight
    utility_usage: float = 0.5


@dataclass
class Profile:
    id: str
    name: str
    provenance: str = "experimental"
    description: str = ""
    reference_player: str = ""  # only for template/demo_derived
    aim: AimParams = field(default_factory=AimParams)
    reaction: ReactionParams = field(default_factory=ReactionParams)
    cognition: CognitionParams = field(default_factory=CognitionParams)
    style: StyleParams = field(default_factory=StyleParams)
    evidence: dict[str, Any] = field(default_factory=dict)  # demo hashes, sample counts, fitted fields

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_json(d: dict[str, Any]) -> "Profile":
        prov = d.get("provenance", "experimental")
        if prov not in PROVENANCES:
            raise ValueError(f"unknown provenance {prov!r}")
        if prov == "demo_derived" and not d.get("evidence", {}).get("demos"):
            raise ValueError(f"profile {d.get('id')}: demo_derived profiles must list source demos in evidence.demos")
        return Profile(
            id=str(d["id"]),
            name=str(d.get("name", d["id"])),
            provenance=prov,
            description=str(d.get("description", "")),
            reference_player=str(d.get("reference_player", "")),
            aim=_load(AimParams, d.get("aim", {})),
            reaction=_load(ReactionParams, d.get("reaction", {})),
            cognition=_load(CognitionParams, d.get("cognition", {})),
            style=_load(StyleParams, d.get("style", {})),
            evidence=dict(d.get("evidence", {})),
        )


def _load(cls, d: dict[str, Any]):
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = set(d) - names
    if unknown:
        raise ValueError(f"{cls.__name__}: unknown fields {sorted(unknown)}")
    return cls(**d)


def blend(profiles: list[Profile], weights: list[float], new_id: str, name: str) -> Profile:
    """Weighted mix of numeric parameters; place preferences are mixed too."""
    if not profiles or len(profiles) != len(weights):
        raise ValueError("need matching profiles and weights")
    tot = sum(weights)
    if tot <= 0:
        raise ValueError("weights must sum to > 0")
    w = [x / tot for x in weights]

    def mix(objs):
        cls = type(objs[0])
        out = {}
        for f in dataclasses.fields(cls):
            vals = [getattr(o, f.name) for o in objs]
            if isinstance(vals[0], bool):
                out[f.name] = sum(wi for wi, v in zip(w, vals) if v) >= 0.5
            elif isinstance(vals[0], int):
                out[f.name] = int(round(sum(wi * v for wi, v in zip(w, vals))))
            elif isinstance(vals[0], float):
                out[f.name] = sum(wi * v for wi, v in zip(w, vals))
            elif isinstance(vals[0], dict):
                keys = set().union(*vals)
                out[f.name] = {k: sum(wi * v.get(k, 0.0) for wi, v in zip(w, vals)) for k in keys}
            else:
                out[f.name] = vals[0]
        return cls(**out)

    return Profile(
        id=new_id,
        name=name,
        provenance="blend",
        description="Blend of " + ", ".join(f"{p.id}:{wi:.2f}" for p, wi in zip(profiles, w)),
        aim=mix([p.aim for p in profiles]),
        reaction=mix([p.reaction for p in profiles]),
        cognition=mix([p.cognition for p in profiles]),
        style=mix([p.style for p in profiles]),
        evidence={"components": [{"id": p.id, "provenance": p.provenance, "weight": wi} for p, wi in zip(profiles, w)]},
    )


class ProfileStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def list(self) -> list[Profile]:
        out = []
        for f in sorted(self.root.glob("*.json")):
            out.append(Profile.from_json(json.loads(f.read_text(encoding="utf-8"))))
        return out

    def get(self, pid: str) -> Profile:
        f = self.root / f"{pid}.json"
        if not f.exists():
            raise KeyError(pid)
        return Profile.from_json(json.loads(f.read_text(encoding="utf-8")))

    def save(self, p: Profile) -> Path:
        if not p.id.replace("_", "").replace("-", "").isalnum():
            raise ValueError("profile id must be alphanumeric with - or _")
        f = self.root / f"{p.id}.json"
        f.write_text(json.dumps(p.to_json(), indent=2, ensure_ascii=False), encoding="utf-8")
        return f

    def delete(self, pid: str) -> None:
        (self.root / f"{pid}.json").unlink(missing_ok=True)
