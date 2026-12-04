"""SQLite persistence: devices, check history and alerts."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, host TEXT NOT NULL,
  check_type TEXT NOT NULL CHECK(check_type IN ('icmp','tcp')), port INTEGER,
  category TEXT NOT NULL DEFAULT 'other', location TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  latency_warn_ms REAL NOT NULL DEFAULT 200, loss_warn_pct REAL NOT NULL DEFAULT 20, down_after INTEGER NOT NULL DEFAULT 2,
  enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  ts TEXT NOT NULL, ok INTEGER NOT NULL, latency_ms REAL, loss_pct REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_checks_dev_ts ON checks(device_id, ts);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', opened_at TEXT NOT NULL, resolved_at TEXT, detail TEXT NOT NULL DEFAULT '');
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        with self._tx() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._db
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    # ---- devices
    def add_device(self, **f: Any) -> dict:
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO devices(name,host,check_type,port,category,location,notes,latency_warn_ms,loss_warn_pct,down_after,enabled,created_at)"
                " VALUES(:name,:host,:check_type,:port,:category,:location,:notes,:latency_warn_ms,:loss_warn_pct,:down_after,:enabled,:created_at)",
                {**f, "created_at": now()})
        return self.device(cur.lastrowid)

    def device(self, did: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM devices WHERE id=?", (did,)).fetchone()
        return dict(r) if r else None

    def devices(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM devices ORDER BY name")]

    def update_device(self, did: int, **f: Any) -> dict | None:
        if not f:
            return self.device(did)
        cols = ",".join(f"{k}=:{k}" for k in f)
        with self._tx() as db:
            db.execute(f"UPDATE devices SET {cols} WHERE id=:id", {**f, "id": did})  # keys come from a fixed allow-list
        return self.device(did)

    def delete_device(self, did: int) -> bool:
        with self._tx() as db:
            return db.execute("DELETE FROM devices WHERE id=?", (did,)).rowcount > 0

    # ---- checks
    def add_check(self, did: int, ok: bool, latency_ms: float | None, loss_pct: float, error: str, ts: str | None = None) -> None:
        with self._tx() as db:
            db.execute("INSERT INTO checks(device_id,ts,ok,latency_ms,loss_pct,error) VALUES(?,?,?,?,?,?)",
                       (did, ts or now(), int(ok), latency_ms, loss_pct, error[:200]))

    def recent_checks(self, did: int, limit: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM checks WHERE device_id=? ORDER BY id DESC LIMIT ?", (did, limit)).fetchall()
        return [dict(r) for r in rows]

    def history(self, did: int, since: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT ts,ok,latency_ms,loss_pct,error FROM checks WHERE device_id=? AND ts>=? ORDER BY ts", (did, since)).fetchall()
        return [dict(r) for r in rows]

    def prune(self, older_than_days: int) -> int:
        with self._tx() as db:
            return db.execute("DELETE FROM checks WHERE ts<?", (ago(older_than_days * 1440),)).rowcount

    # ---- alerts
    def open_alert(self, did: int, kind: str, detail: str) -> bool:
        with self._tx() as db:
            if db.execute("SELECT 1 FROM alerts WHERE device_id=? AND kind=? AND status='open'", (did, kind)).fetchone():
                return False
            db.execute("INSERT INTO alerts(device_id,kind,opened_at,detail) VALUES(?,?,?,?)", (did, kind, now(), detail[:300]))
            return True

    def resolve_alert(self, did: int, kind: str) -> bool:
        with self._tx() as db:
            return db.execute("UPDATE alerts SET status='resolved', resolved_at=? WHERE device_id=? AND kind=? AND status='open'",
                              (now(), did, kind)).rowcount > 0

    def alerts(self, status: str | None = None, limit: int = 200) -> list[dict]:
        q = "SELECT a.*, d.name AS device FROM alerts a JOIN devices d ON d.id=a.device_id"
        args: list[Any] = []
        if status:
            q += " WHERE a.status=?"
            args.append(status)
        with self._lock:
            return [dict(r) for r in self._db.execute(q + " ORDER BY a.id DESC LIMIT ?", (*args, limit))]
