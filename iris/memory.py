"""MEMORY module: durable records with provenance, confirmation status and correction history (spec 07)."""
from __future__ import annotations

import json
import time

from .store import Store, new_id


class Memory:
    def __init__(self, store: Store):
        self.s = store

    def remember(self, subject: str, content: str, *, source: str, status: str = "confirmed",
                 confidence: float = 1.0, kind: str = "fact") -> dict:
        subject = subject.strip().lower()
        now = time.time()
        rid = new_id("mem")
        self.s.execute(
            "INSERT INTO memory(id,subject,content,kind,source,confidence,status,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (rid, subject, content.strip(), kind, source, confidence, status, now, now))
        return self.get(rid)

    def get(self, rid: str) -> dict | None:
        rows = self.s.query("SELECT * FROM memory WHERE id=?", (rid,))
        return rows[0] if rows else None

    def current(self, subject: str) -> list[dict]:
        """Live (not superseded, not deleted) records for a subject, confirmed first."""
        return self.s.query(
            "SELECT * FROM memory WHERE subject=? AND superseded_by IS NULL AND deleted=0 "
            "ORDER BY CASE status WHEN 'confirmed' THEN 0 ELSE 1 END, updated_at DESC",
            (subject.strip().lower(),))

    def search(self, text: str, limit: int = 10) -> list[dict]:
        like = f"%{text.strip().lower()}%"
        return self.s.query(
            "SELECT * FROM memory WHERE superseded_by IS NULL AND deleted=0 AND "
            "(subject LIKE ? OR lower(content) LIKE ?) ORDER BY updated_at DESC LIMIT ?",
            (like, like, limit))

    @staticmethod
    def _words(text: str) -> set[str]:
        import re
        t = re.sub(r"'s\b|’s\b", "", text.lower())
        words = {w.rstrip("s") if len(w) > 3 else w for w in re.findall(r"[a-z0-9]+", t)}
        return words - {"my", "the", "a", "an", "of", "is", "what", "who", "me", "do", "you", "i", "am"}

    def find(self, query: str, limit: int = 5) -> list[dict]:
        """Live confirmed facts matching a spoken question loosely: "sister name" finds "sister's name",
        "college" finds "college name", "what do I eat" finds "diet: eats paneer and dal"."""
        q = self._words(query)
        if not q:
            return []
        scored = []
        for rec in self.all_live(200):
            if rec["status"] != "confirmed":
                continue
            subj, body = self._words(rec["subject"]), self._words(rec["content"])
            score = 3 * len(q & subj) + len(q & body) + (5 if subj == q else 0)
            if score:
                scored.append((score, rec["updated_at"], rec))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [r for _, _, r in scored[:limit]]

    def correct(self, subject: str, new_content: str, *, source: str) -> dict:
        """Create a new confirmed record that supersedes all live records for the subject."""
        old = self.current(subject)
        new = self.remember(subject, new_content, source=source, status="confirmed")
        for rec in old:
            self.s.execute("UPDATE memory SET superseded_by=?, updated_at=? WHERE id=?",
                           (new["id"], time.time(), rec["id"]))
        if old:
            self.s.execute("UPDATE memory SET supersedes=? WHERE id=?",
                           (",".join(r["id"] for r in old), new["id"]))
        return self.get(new["id"])

    def history(self, subject: str) -> list[dict]:
        return self.s.query("SELECT * FROM memory WHERE subject=? ORDER BY created_at",
                            (subject.strip().lower(),))

    def forget(self, subject: str) -> int:
        cur = self.s.execute("UPDATE memory SET deleted=1, updated_at=? WHERE subject=? AND deleted=0",
                             (time.time(), subject.strip().lower()))
        return cur.rowcount

    def export(self) -> str:
        return json.dumps(self.s.query("SELECT * FROM memory WHERE deleted=0 ORDER BY created_at"),
                          indent=2)

    def all_live(self, limit: int = 50) -> list[dict]:
        return self.s.query("SELECT * FROM memory WHERE superseded_by IS NULL AND deleted=0 "
                            "ORDER BY updated_at DESC LIMIT ?", (limit,))
