"""REST API smoke test against an isolated config (temp data/db, real maps/profiles/models)."""
import json

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT

GETS = ["status", "modes", "maps", "profiles", "difficulty", "demos", "models", "stats/summary", "stats/progress",
        "stats/history", "stats/recommendations", "stats/ratings", "stats/ttfs", "scenarios", "settings",
        "diagnostics", "training/status", "demo_rounds"]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    cfg = json.loads((ROOT / "config" / "phantom.json").read_text(encoding="utf-8"))
    cfg.update({"data_dir": str(tmp_path / "data"), "runtime_dir": str(tmp_path / "rt"), "logs_dir": str(tmp_path / "logs"),
                "db_path": str(tmp_path / "data" / "p.db"), "cache_dir": str(tmp_path / "cache"),
                "demos_dir": str(tmp_path / "demos"), "bridge_port": 27699})
    f = tmp_path / "phantom.json"
    f.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("PHANTOM_CONFIG", str(f))
    import phantom.server.app as A

    with TestClient(A.app) as c:
        yield c


def test_all_get_endpoints(client):
    for u in GETS:
        r = client.get("/api/" + u)
        assert r.status_code == 200, (u, r.text[:200])


def test_maps_and_modes_content(client):
    maps = client.get("/api/maps").json()
    mirage = next(m for m in maps if m["map"] == "de_mirage")
    assert mirage["has_nav"] and mirage["areas"] > 1000
    assert {m["id"] for m in client.get("/api/modes").json()} >= {"duels", "prefire", "peek", "retake", "clutch",
                                                                   "site_defense", "full_match", "demo_challenge",
                                                                   "adaptive", "custom"}


def test_plugin_actions_require_connection(client):
    assert client.post("/api/plugin/probe").status_code == 409


def test_profile_rules(client):
    r = client.post("/api/profiles", json={"id": "fake_pro", "provenance": "demo_derived", "evidence": {"demos": ["x"]}})
    assert r.status_code == 400  # only the fitting pipeline may create demo_derived profiles
    r = client.post("/api/profiles/blend", json={"id": "tmp_blend_test", "name": "t", "components": {"anchor": 1, "lurker": 1}})
    assert r.status_code == 200 and r.json()["provenance"] == "blend"
    assert client.delete("/api/profiles/tmp_blend_test").status_code == 200


def test_settings_whitelist(client):
    assert client.post("/api/settings", json={"db_path": "/etc/passwd"}).status_code == 400


def test_upload_rejects_non_demo(client):
    r = client.post("/api/demos/upload", files={"file": ("x.dem", b"not a demo", "application/octet-stream")})
    assert r.status_code == 400


def test_session_start_without_plugin_is_safe(client):
    r = client.post("/api/session/start", json={"mode": "duels", "map": "de_mirage", "difficulty": "faceit10"})
    assert r.status_code == 200
    assert client.post("/api/session/stop").json()["status"] == "idle"
    assert client.post("/api/session/start", json={"mode": "nope", "map": "de_mirage"}).status_code == 400
