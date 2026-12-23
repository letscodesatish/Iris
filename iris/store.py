"""SQLite persistence: tasks, task events, memory (with supersession), approvals, audit (spec 05, 07, 21)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, correlation_id TEXT NOT NULL, objective TEXT NOT NULL,
  trigger TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 3, state TEXT NOT NULL,
  action TEXT, args TEXT, idempotency_key TEXT UNIQUE, result TEXT, error TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS task_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, from_state TEXT,
  to_state TEXT NOT NULL, note TEXT, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memory (
  id TEXT PRIMARY KEY, subject TEXT NOT NULL, content TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'fact', source TEXT NOT NULL, confidence REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('confirmed','suggested','estimate')),
  supersedes TEXT, superseded_by TEXT, deleted INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_subject ON memory(subject);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, action TEXT NOT NULL, target TEXT NOT NULL, scope TEXT,
  params_hash TEXT NOT NULL, granted_by TEXT NOT NULL, expires_at REAL,
  revoked INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, correlation_id TEXT, trigger TEXT, objective TEXT,
  source TEXT, decision TEXT NOT NULL, operation TEXT, target TEXT, result TEXT,
  evidence TEXT, error TEXT, at REAL NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        """Close under the lock, so a background thread is never mid-query on a closing connection."""
        with self._lock:
            self.db.close()

    def execute(self, sql: str, params=()):
        with self._lock:
            return self.db.execute(sql, params)

    def query(self, sql: str, params=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def audit(self, *, decision: str, correlation_id=None, trigger=None, objective=None,
              source=None, operation=None, target=None, result=None, evidence=None, error=None):
        self.execute(
            "INSERT INTO audit(correlation_id,trigger,objective,source,decision,operation,target,"
            "result,evidence,error,at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (correlation_id, trigger, objective, source, decision, operation, target, result,
             json.dumps(evidence) if evidence is not None else None, error, time.time()),
        )
