"""SQLite persistence. Small, boring, one file.

What is stored (and only this):
  history   15-second buckets of every persisted metric (avg + max), one JSON row per bucket
  sessions  foreground-app sessions: app name, window title, start/end, idle flag
  events    signals raised by analyzers
  insights  text written by the local model
No screenshots, keystrokes, audio or file contents are ever stored.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS history (ts INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY, start REAL NOT NULL, end REAL NOT NULL,
    app TEXT NOT NULL, title TEXT, afk INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_start ON sessions(start);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, severity TEXT NOT NULL,
    title TEXT NOT NULL, body TEXT, data TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS insights (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, model TEXT, text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: Path, bucket_seconds: int = 15, retention_days: int = 30):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.bucket = bucket_seconds
        self.retention_days = retention_days
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._lock = threading.Lock()
        self._acc_ts: int | None = None
        self._acc: dict[str, list[float]] = {}  # key -> [sum, count, max]

    def _migrate(self) -> None:
        """Additive, idempotent schema changes between versions."""
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(sessions)")}
        if "exe" not in cols:  # v1.0.1: sessions remember the executable
            self._db.execute("ALTER TABLE sessions ADD COLUMN exe TEXT")
        self._db.execute("CREATE INDEX IF NOT EXISTS insights_kind ON insights(kind)")

    # ---- low level -----------------------------------------------------
    def execute(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, tuple(args))

    def query(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._db.execute(sql, tuple(args))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            if p.exists():
                total += p.stat().st_size
        return total

    # ---- metric history ------------------------------------------------
    def accumulate(self, metrics: dict[str, float], t: float | None = None) -> None:
        t = t or time.time()
        b = int(t // self.bucket) * self.bucket
        if self._acc_ts is not None and b != self._acc_ts:
            self._flush()
        self._acc_ts = b
        for k, v in metrics.items():
            if v is None:
                continue
            a = self._acc.get(k)
            if a is None:
                self._acc[k] = [v, 1, v]
            else:
                a[0] += v
                a[1] += 1
                if v > a[2]:
                    a[2] = v

    def _flush(self) -> None:
        if not self._acc or self._acc_ts is None:
            return
        data = {k: [round(s / n, 3), round(m, 3)] for k, (s, n, m) in self._acc.items()}
        self.execute("INSERT OR REPLACE INTO history(ts, data) VALUES (?, ?)", (self._acc_ts, json.dumps(data)))
        self._acc = {}

    def history(self, keys: list[str], start: float, end: float, points: int = 600) -> dict[str, Any]:
        rows = self.query("SELECT ts, data FROM history WHERE ts >= ? AND ts <= ? ORDER BY ts", (int(start), int(end)))
        step = max(self.bucket, int((end - start) / max(points, 1)))
        step = int(step // self.bucket) * self.bucket or self.bucket
        buckets: dict[int, dict[str, list[float]]] = {}
        for r in rows:
            data = json.loads(r["data"])
            b = int(r["ts"] // step) * step
            slot = buckets.setdefault(b, {})
            for k in keys:
                v = data.get(k)
                if v is None:
                    continue
                s = slot.get(k)
                if s is None:
                    slot[k] = [v[0], 1, v[1]]
                else:
                    s[0] += v[0]
                    s[1] += 1
                    s[2] = max(s[2], v[1])
        ts = sorted(buckets)
        series = {k: {"avg": [], "max": []} for k in keys}
        for b in ts:
            slot = buckets[b]
            for k in keys:
                s = slot.get(k)
                series[k]["avg"].append(round(s[0] / s[1], 3) if s else None)
                series[k]["max"].append(s[2] if s else None)
        return {"t": ts, "step": step, "series": series}

    # ---- sessions ------------------------------------------------------
    def upsert_session(self, sid: int | None, start: float, end: float, app: str, title: str, afk: bool,
                       exe: str | None = None) -> int:
        if sid is None:
            cur = self.execute(
                "INSERT INTO sessions(start, end, app, title, afk, exe) VALUES (?,?,?,?,?,?)",
                (start, end, app, title, int(afk), exe),
            )
            return cur.lastrowid
        self.execute("UPDATE sessions SET end=?, title=? WHERE id=?", (end, title, sid))
        return sid

    def sessions(self, start: float, end: float, app: str | None = None) -> list[dict]:
        sql = "SELECT id, start, end, app, title, afk, exe FROM sessions WHERE end >= ? AND start <= ?"
        args: list = [start, end]
        if app is not None:
            sql += " AND app = ?"
            args.append(app)
        return self.query(sql + " ORDER BY start", args)

    def insight(self, kind: str) -> dict | None:
        rows = self.query("SELECT id, ts, kind, model, text FROM insights WHERE kind = ? ORDER BY ts DESC LIMIT 1", (kind,))
        return rows[0] if rows else None

    # ---- events & insights --------------------------------------------
    def add_event(self, ev: dict[str, Any]) -> int:
        cur = self.execute(
            "INSERT INTO events(ts, kind, severity, title, body, data) VALUES (?,?,?,?,?,?)",
            (ev["ts"], ev["kind"], ev["severity"], ev["title"], ev.get("body"), json.dumps(ev.get("data"))),
        )
        return cur.lastrowid

    def events(self, since: float, limit: int = 100) -> list[dict]:
        rows = self.query(
            "SELECT id, ts, kind, severity, title, body, data FROM events WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
            (since, limit),
        )
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else None
        return rows

    def add_insight(self, kind: str, model: str, text: str) -> dict:
        ts = time.time()
        cur = self.execute("INSERT INTO insights(ts, kind, model, text) VALUES (?,?,?,?)", (ts, kind, model, text))
        return {"id": cur.lastrowid, "ts": ts, "kind": kind, "model": model, "text": text}

    def insights(self, limit: int = 10) -> list[dict]:
        """Briefs only (hourly/manual); recaps and app notes are fetched by kind."""
        return self.query(
            "SELECT id, ts, kind, model, text FROM insights WHERE kind IN ('hourly','manual') ORDER BY ts DESC LIMIT ?",
            (limit,))

    # ---- small settings and caches (JSON values) ------------------------
    def kv_get(self, key: str, default: Any = None) -> Any:
        rows = self.query("SELECT value FROM kv WHERE key = ?", (key,))
        if not rows:
            return default
        try:
            return json.loads(rows[0]["value"])
        except ValueError:
            return default

    def kv_set(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, json.dumps(value)))

    # ---- housekeeping -------------------------------------------------
    def prune(self) -> None:
        cutoff = time.time() - self.retention_days * 86400
        self.execute("DELETE FROM history WHERE ts < ?", (cutoff,))
        self.execute("DELETE FROM events WHERE ts < ?", (cutoff,))

    def close(self) -> None:
        try:
            self._flush()
        finally:
            with self._lock:
                self._db.close()
