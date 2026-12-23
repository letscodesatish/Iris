"""Task state machine with persisted transitions and idempotency (spec 05)."""
from __future__ import annotations

import json
import time

from .store import Store, new_id

TRANSITIONS = {
    "QUEUED": {"PLANNED", "CANCELLED", "BLOCKED"},
    "PLANNED": {"WAITING_FOR_APPROVAL", "RUNNING", "CANCELLED", "BLOCKED"},
    "WAITING_FOR_APPROVAL": {"RUNNING", "CANCELLED", "BLOCKED"},
    "RUNNING": {"VERIFYING", "FAILED", "CANCELLED"},
    "VERIFYING": {"SUCCEEDED", "FAILED"},
    "BLOCKED": {"QUEUED", "CANCELLED"},
    "FAILED": {"QUEUED"},
    "SUCCEEDED": set(),
    "CANCELLED": set(),
}
ACTIVE = ("QUEUED", "PLANNED", "WAITING_FOR_APPROVAL", "RUNNING", "VERIFYING")


class InvalidTransition(RuntimeError):
    pass


class Tasks:
    def __init__(self, store: Store):
        self.s = store

    def create(self, objective: str, *, trigger: str, action: str | None = None, args: dict | None = None,
               priority: int = 3, correlation_id: str | None = None,
               idempotency_key: str | None = None) -> dict:
        if idempotency_key:
            existing = self.s.query("SELECT * FROM tasks WHERE idempotency_key=?", (idempotency_key,))
            if existing:
                return existing[0]
        tid, now = new_id("task"), time.time()
        self.s.execute(
            "INSERT INTO tasks(id,correlation_id,objective,trigger,priority,state,action,args,"
            "idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tid, correlation_id or new_id("corr"), objective, trigger, priority, "QUEUED", action,
             json.dumps(args or {}), idempotency_key, now, now))
        self.s.execute("INSERT INTO task_events(task_id,from_state,to_state,note,at) VALUES (?,?,?,?,?)",
                       (tid, None, "QUEUED", "created", now))
        return self.get(tid)

    def get(self, tid: str) -> dict:
        return self.s.query("SELECT * FROM tasks WHERE id=?", (tid,))[0]

    def move(self, tid: str, to_state: str, note: str = "", *, result=None, error=None) -> dict:
        task = self.get(tid)
        if to_state not in TRANSITIONS[task["state"]]:
            raise InvalidTransition(f"{task['state']} -> {to_state}")
        now = time.time()
        self.s.execute("UPDATE tasks SET state=?, updated_at=?, result=COALESCE(?,result), "
                       "error=COALESCE(?,error) WHERE id=?",
                       (to_state, now, json.dumps(result) if result is not None else None, error, tid))
        self.s.execute("INSERT INTO task_events(task_id,from_state,to_state,note,at) VALUES (?,?,?,?,?)",
                       (tid, task["state"], to_state, note, now))
        return self.get(tid)

    def cancel_all_active(self, note: str) -> int:
        n = 0
        for t in self.s.query(f"SELECT id,state FROM tasks WHERE state IN ({','.join('?'*len(ACTIVE))})", ACTIVE):
            if "CANCELLED" in TRANSITIONS[t["state"]]:
                self.move(t["id"], "CANCELLED", note)
                n += 1
            elif t["state"] == "VERIFYING":
                self.move(t["id"], "FAILED", note, error="cancelled during verification")
                n += 1
        return n

    def list(self, states: tuple[str, ...] | None = None, limit: int = 50) -> list[dict]:
        if states:
            return self.s.query(f"SELECT * FROM tasks WHERE state IN ({','.join('?'*len(states))}) "
                                "ORDER BY priority, created_at LIMIT ?", (*states, limit))
        return self.s.query("SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,))

    def events(self, tid: str) -> list[dict]:
        return self.s.query("SELECT * FROM task_events WHERE task_id=? ORDER BY id", (tid,))
