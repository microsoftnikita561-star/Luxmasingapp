"""SQLite statistics: sessions, attempts, measurements, difficulty history."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started REAL NOT NULL, ended REAL, mode TEXT NOT NULL, map TEXT NOT NULL,
  difficulty TEXT NOT NULL, settings TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES sessions(id),
  started REAL NOT NULL, ended REAL NOT NULL, mode TEXT NOT NULL, map TEXT NOT NULL,
  scenario TEXT NOT NULL, zone TEXT NOT NULL DEFAULT '', difficulty TEXT NOT NULL,
  difficulty_rating REAL, profile TEXT NOT NULL DEFAULT '', result TEXT NOT NULL,
  kills INTEGER NOT NULL DEFAULT 0, deaths INTEGER NOT NULL DEFAULT 0,
  damage INTEGER NOT NULL DEFAULT 0, duration REAL NOT NULL, details TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_attempts_time ON attempts(ended);
CREATE TABLE IF NOT EXISTS measurements (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attempt_id INTEGER REFERENCES attempts(id), t REAL NOT NULL,
  kind TEXT NOT NULL, value REAL NOT NULL, details TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS rating_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL NOT NULL, mode TEXT NOT NULL,
  user_rating REAL NOT NULL, bot_rating REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


class StatsDB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _q(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _x(self, sql: str, args=()) -> int:
        with self._lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return int(cur.lastrowid or 0)

    # --------------------------------------------------------------- writes
    def start_session(self, mode: str, map_name: str, difficulty: str, settings: dict) -> int:
        return self._x("INSERT INTO sessions(started, mode, map, difficulty, settings) VALUES (?,?,?,?,?)",
                       (time.time(), mode, map_name, difficulty, json.dumps(settings)))

    def end_session(self, sid: int) -> None:
        self._x("UPDATE sessions SET ended=? WHERE id=?", (time.time(), sid))

    def add_attempt(self, session_id: int, **a) -> int:
        return self._x(
            "INSERT INTO attempts(session_id, started, ended, mode, map, scenario, zone, difficulty, difficulty_rating,"
            " profile, result, kills, deaths, damage, duration, details) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (session_id, a["started"], a["ended"], a["mode"], a["map"], a["scenario"], a.get("zone", ""),
             a["difficulty"], a.get("difficulty_rating"), a.get("profile", ""), a["result"], a.get("kills", 0),
             a.get("deaths", 0), a.get("damage", 0), a["ended"] - a["started"], json.dumps(a.get("details", {}))),
        )

    def add_measurement(self, attempt_id: int | None, kind: str, value: float, details: dict | None = None) -> None:
        self._x("INSERT INTO measurements(attempt_id, t, kind, value, details) VALUES (?,?,?,?,?)",
                (attempt_id, time.time(), kind, float(value), json.dumps(details or {})))

    def add_rating(self, mode: str, user: float, bot: float) -> None:
        self._x("INSERT INTO rating_history(t, mode, user_rating, bot_rating) VALUES (?,?,?,?)", (time.time(), mode, user, bot))

    def set_kv(self, k: str, v) -> None:
        self._x("INSERT INTO kv(k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))

    def get_kv(self, k: str, default=None):
        r = self._q("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r[0]["v"]) if r else default

    # ---------------------------------------------------------------- reads
    def attempts(self, limit: int = 200, mode: str | None = None) -> list[dict]:
        if mode:
            return self._q("SELECT * FROM attempts WHERE mode=? ORDER BY ended DESC LIMIT ?", (mode, limit))
        return self._q("SELECT * FROM attempts ORDER BY ended DESC LIMIT ?", (limit,))

    def sessions(self, limit: int = 100) -> list[dict]:
        return self._q("SELECT s.*, (SELECT COUNT(*) FROM attempts a WHERE a.session_id=s.id) AS attempts,"
                       " (SELECT SUM(result='win') FROM attempts a WHERE a.session_id=s.id) AS wins"
                       " FROM sessions s ORDER BY started DESC LIMIT ?", (limit,))

    def summary(self, since: float = 0.0) -> dict:
        tot = self._q("SELECT COUNT(*) n, SUM(result='win') w, AVG(duration) d FROM attempts WHERE ended>=?", (since,))[0]
        rt = self._q("SELECT COUNT(*) n, AVG(value) m FROM measurements WHERE kind='user_ttfs' AND t>=?", (since,))[0]
        med = self._q("SELECT value FROM measurements WHERE kind='user_ttfs' AND t>=? ORDER BY value", (since,))
        return {
            "attempts": tot["n"] or 0,
            "wins": int(tot["w"] or 0),
            "win_rate": round((tot["w"] or 0) / tot["n"], 4) if tot["n"] else None,
            "avg_duration_s": round(tot["d"], 2) if tot["d"] else None,
            "ttfs_n": rt["n"] or 0,
            "ttfs_median_s": round(med[len(med) // 2]["value"], 3) if med else None,
        }

    def by(self, column: str, since: float = 0.0) -> list[dict]:
        if column not in ("mode", "zone", "scenario", "profile", "difficulty", "map"):
            raise ValueError(column)
        return self._q(f"SELECT {column} AS key, COUNT(*) n, SUM(result='win') w, AVG(duration) d FROM attempts"
                       f" WHERE ended>=? GROUP BY {column} ORDER BY n DESC", (since,))

    def progress(self, bucket: str = "day", since: float = 0.0) -> list[dict]:
        fmt = {"day": "%Y-%m-%d", "week": "%Y-W%W", "month": "%Y-%m"}[bucket]
        return self._q(f"SELECT strftime('{fmt}', ended, 'unixepoch', 'localtime') AS bucket, COUNT(*) n,"
                       f" SUM(result='win') w FROM attempts WHERE ended>=? GROUP BY bucket ORDER BY bucket", (since,))

    def hardest(self, min_n: int = 3, limit: int = 5) -> list[dict]:
        return self._q("SELECT mode, scenario, zone, COUNT(*) n, SUM(result='win')*1.0/COUNT(*) wr FROM attempts"
                       " GROUP BY mode, scenario, zone HAVING n>=? ORDER BY wr ASC, n DESC LIMIT ?", (min_n, limit))

    def ratings(self, limit: int = 300) -> list[dict]:
        return self._q("SELECT * FROM rating_history ORDER BY t DESC LIMIT ?", (limit,))

    def ttfs_series(self, limit: int = 500) -> list[dict]:
        return self._q("SELECT t, value FROM measurements WHERE kind='user_ttfs' ORDER BY t DESC LIMIT ?", (limit,))
