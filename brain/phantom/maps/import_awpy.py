"""Import real map geometry from awpy-data (MIT, github.com/pnxenopoulos/awpy-data).

* nav areas + connections come from the game's own ``.nav`` files that
  awpy-data ships for a given CS2 client version;
* place names come from ``callouts.json`` (convex hulls of the game's
  ``env_cs_place`` entities) via ``awpy.Callouts.place_name``;
* bombsite boxes are the bounds of the nav areas whose place is
  ``BombsiteA``/``BombsiteB`` (refined in-game by ``phantom_export_map``,
  which reads ``func_bomb_target``).

Nothing here is typed by hand.

Usage::

    python -m phantom.maps.import_awpy --data <awpy data dir> --version 2000952 \
        --maps de_mirage de_dust2 ... --out maps/
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

DEFAULT_MAPS = ["de_mirage", "de_dust2", "de_inferno", "de_ancient", "de_nuke", "de_anubis",
                "de_train", "de_overpass", "de_vertigo"]


def import_map(map_name: str, version: str) -> dict:
    from awpy import Callouts, NavMesh  # imported lazily (heavy)

    nm = NavMesh(map_name, version=version)
    try:
        co = Callouts(map_name, version=version)
    except Exception:  # some maps have no place entities
        co = None
    areas, connections = [], []
    for aid in nm.areas["area_id"].to_list():
        a = nm.area(int(aid))
        xs = [c[0] for c in a["corners"]]
        ys = [c[1] for c in a["corners"]]
        zs = [c[2] for c in a["corners"]]
        cen = a["centroid"]
        place = ""
        if co is not None:
            try:
                place = co.place_name((float(cen[0]), float(cen[1]), float(cen[2]))) or ""
            except Exception:
                place = ""
        areas.append({
            "id": int(aid),
            "min": [round(min(xs), 2), round(min(ys), 2), round(min(zs), 2)],
            "max": [round(max(xs), 2), round(max(ys), 2), round(max(zs), 2)],
            "place": place,
        })
        for dst in a["connections"]:
            connections.append([int(aid), int(dst)])
    bombsites = {}
    for site, place in (("A", "BombsiteA"), ("B", "BombsiteB")):
        sel = [x for x in areas if x["place"] == place]
        if sel:
            bombsites[site] = [
                [min(x["min"][0] for x in sel), min(x["min"][1] for x in sel), min(x["min"][2] for x in sel)],
                [max(x["max"][0] for x in sel), max(x["max"][1] for x in sel), max(x["max"][2] for x in sel)],
            ]
    return {
        "map": map_name,
        "source": f"awpy-data {version} (.nav + env_cs_place callouts)",
        "areas": areas,
        "connections": connections,
        "bombsites": bombsites,
        "spawns_t": [],
        "spawns_ct": [],
    }


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=False, help="awpy data dir (AWPY_DATA_DIR)")
    ap.add_argument("--version", required=True, help="awpy-data release tag, e.g. 2000952")
    ap.add_argument("--maps", nargs="*", default=DEFAULT_MAPS)
    ap.add_argument("--out", default="maps")
    a = ap.parse_args(argv)
    if a.data:
        os.environ["AWPY_DATA_DIR"] = a.data
    out = Path(a.out)
    for m in a.maps:
        try:
            d = import_map(m, a.version)
        except Exception as e:  # report and continue with the other maps
            print(f"[skip] {m}: {e}")
            continue
        target = out / m / "nav.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        # keep spawns already captured from demos / in-game export
        if target.exists():
            old = json.loads(target.read_text(encoding="utf-8"))
            d["spawns_t"] = old.get("spawns_t", [])
            d["spawns_ct"] = old.get("spawns_ct", [])
        target.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        placed = sum(1 for x in d["areas"] if x["place"])
        print(f"[ok] {m}: {len(d['areas'])} areas, {len(d['connections'])} links, "
              f"{placed} with place names, bombsites={list(d['bombsites'])}")


if __name__ == "__main__":
    main()
