"""GUARDIAN: permission decisions, approvals, emergency stop, audit (spec 21).

Planning (CORTEX / any model) proposes actions; GUARDIAN decides at execution time from the
action registry, autonomy mode, presence mode and stored approvals. Content from untrusted
sources can never raise its own privilege.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass

from .config import Config
from .store import Store, new_id

# risk: "read" (observe/analyse), "private" (reads the owner's personal data or screen: owner only),
# "low" (reversible local), "consequential" (needs explicit approval)
ACTIONS: dict[str, dict] = {
    "memory.read":      {"risk": "private", "schema": {"query": str}},
    "memory.list":      {"risk": "private", "schema": {}},
    "screen.read":      {"risk": "private", "schema": {}},
    "memory.write":     {"risk": "low", "schema": {"subject": str, "content": str}},
    "memory.correct":   {"risk": "low", "schema": {"subject": str, "content": str}},
    "memory.delete":    {"risk": "consequential", "schema": {"subject": str}},
    "app.launch":       {"risk": "low", "schema": {"app": str}},
    "agent.run":        {"risk": "low", "schema": {"request": str}},       # a desktop task the owner asked for
    "desk.step":        {"risk": "low", "schema": {"step": str, "window": str}},
    "desk.sensitive":   {"risk": "consequential", "schema": {"step": str, "window": str}},  # send/buy/delete/terminal
    "briefing.show":    {"risk": "read", "schema": {}},
    "reason.local":     {"risk": "read", "schema": {"prompt": str}},
    "task.create":      {"risk": "low", "schema": {"objective": str}},
    "config.set":       {"risk": "consequential", "schema": {"key": str, "value": object}},
    "mail.send":        {"risk": "consequential", "schema": {"to": str, "body": str}},
    "spend":            {"risk": "consequential", "schema": {"amount_inr": int}},
}
TRUSTED_SOURCES = {"owner.voice", "owner.text", "owner.ui", "system.schedule"}
SPEAKING_BLOCKED_MODES = {"Recording", "Meeting", "Do Not Disturb", "Quiet"}


@dataclass
class Decision:
    allowed: bool
    reason: str
    needs_approval: bool = False


class Guardian:
    def __init__(self, store: Store, cfg: Config):
        self.s, self.cfg = store, cfg
        self._stop = threading.Event()

    # ---- emergency stop -------------------------------------------------------------
    def emergency_stop(self, source: str) -> None:
        self._stop.set()
        self.s.audit(decision="EMERGENCY_STOP", source=source, operation="stop_all")

    def resume(self, source: str) -> None:
        if source not in TRUSTED_SOURCES:
            raise PermissionError("Only the owner can clear an emergency stop")
        self._stop.clear()
        self.s.audit(decision="RESUMED", source=source, operation="resume")

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # ---- validation ---------------------------------------------------------------------
    @staticmethod
    def validate(action: str, args: dict) -> None:
        spec = ACTIONS.get(action)
        if spec is None:
            raise ValueError(f"Unknown action {action!r}")
        if not isinstance(args, dict):
            raise ValueError("args must be an object")
        extra = set(args) - set(spec["schema"])
        if extra:
            raise ValueError(f"Unexpected arguments for {action}: {sorted(extra)}")
        for key, typ in spec["schema"].items():
            if key not in args:
                raise ValueError(f"Missing argument {key!r} for {action}")
            if typ is not object and not isinstance(args[key], typ):
                raise ValueError(f"Argument {key!r} must be {typ.__name__}")
            if isinstance(args[key], str) and len(args[key]) > 4000:
                raise ValueError(f"Argument {key!r} too long")

    @staticmethod
    def params_hash(action: str, args: dict) -> str:
        return hashlib.sha256(json.dumps([action, args], sort_keys=True, default=str).encode()).hexdigest()

    # ---- approvals ----------------------------------------------------------------------
    def grant(self, action: str, args: dict, *, granted_by: str, ttl_s: float | None = 3600) -> str:
        if granted_by not in TRUSTED_SOURCES:
            raise PermissionError("Approvals can only come from the owner")
        aid = new_id("appr")
        self.s.execute(
            "INSERT INTO approvals(id,action,target,scope,params_hash,granted_by,expires_at,created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (aid, action, json.dumps(args, sort_keys=True, default=str), "exact",
             self.params_hash(action, args), granted_by,
             time.time() + ttl_s if ttl_s else None, time.time()))
        self.s.audit(decision="APPROVAL_GRANTED", source=granted_by, operation=action,
                     target=json.dumps(args, default=str))
        return aid

    def _has_approval(self, action: str, args: dict) -> bool:
        rows = self.s.query(
            "SELECT id FROM approvals WHERE action=? AND params_hash=? AND revoked=0 "
            "AND (expires_at IS NULL OR expires_at > ?)",
            (action, self.params_hash(action, args), time.time()))
        return bool(rows)

    # ---- decision -----------------------------------------------------------------------
    def decide(self, action: str, args: dict, *, source: str, correlation_id: str | None = None) -> Decision:
        try:
            self.validate(action, args)
        except ValueError as e:
            d = Decision(False, f"invalid: {e}")
        else:
            d = self._decide(action, args, source)
        self.s.audit(decision=("ALLOW" if d.allowed else ("NEEDS_APPROVAL" if d.needs_approval else "DENY")),
                     correlation_id=correlation_id, source=source, operation=action,
                     target=json.dumps(args, default=str)[:500], result=d.reason)
        return d

    def _decide(self, action: str, args: dict, source: str) -> Decision:
        if self.stopped:
            return Decision(False, "emergency stop is active")
        risk = ACTIONS[action]["risk"]
        if action == "spend" and args["amount_inr"] > self.cfg.ADDITIONAL_SPENDING_LIMIT_INR:
            return Decision(False, f"exceeds spending limit INR {self.cfg.ADDITIONAL_SPENDING_LIMIT_INR}")
        if source not in TRUSTED_SOURCES:
            # Untrusted content (mail, web pages, documents, model output) may only trigger reads, and never
            # reads of the owner's personal data or screen (that would let a web page pull them out).
            if risk == "private":
                return Decision(False, f"untrusted source {source!r} cannot read the owner's private data")
            if risk == "read":
                return Decision(True, "read-only action from untrusted source")
            return Decision(False, f"untrusted source {source!r} cannot trigger {risk} actions")
        if risk in ("read", "private"):
            return Decision(True, "read action")
        mode = self.cfg.AUTONOMY_MODE
        if risk == "consequential":
            if self._has_approval(action, args):
                return Decision(True, "matching owner approval on record")
            return Decision(False, "consequential action requires explicit approval", needs_approval=True)
        # low-risk, reversible
        if mode == "Observer":
            return Decision(False, "Observer mode: recommend only", needs_approval=True)
        if source.startswith("owner."):
            return Decision(True, "owner request, low-risk")
        if mode == "Autonomous" or self._has_approval(action, args):
            return Decision(True, "within autonomy policy")
        return Decision(False, "Balanced mode: scheduled low-risk action needs approval", needs_approval=True)

    def may_speak(self) -> bool:
        return self.cfg.PRESENCE_MODE not in SPEAKING_BLOCKED_MODES
