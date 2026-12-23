"""AGENT: do desktop tasks for the owner — plan (iris/plans.py), check every step with GUARDIAN, act with
HANDS (iris/hands.py), verify, and report what actually happened.

Safety shape:
- Only the owner (voice / chat) can start a task; the plan comes from the owner's words alone. The model that
  plans never sees page or screen content, so a web page can't steer what Iris does.
- Each step is judged by plans.sensitivity(): sending messages, buying, deleting, typing into terminals or
  system settings pause the task until the owner says "approve" (for exactly that step); some things are
  refused outright (typing into a password box).
- "stop" / the emergency stop cancel between steps and while typing.
- Every step is written to the audit log.
"""
from __future__ import annotations

import json
import threading
import time

from . import hands, plans, screen


class Pending:
    """A task paused before a step that needs the owner's approval."""

    def __init__(self, steps, index, request, corr, reason, params):
        self.steps, self.index, self.request, self.corr = steps, index, request, corr
        self.reason, self.params, self.at = reason, params, time.time()

    @property
    def expired(self) -> bool:
        return time.time() - self.at > 180


class Agent:
    def __init__(self, engine):
        self.e = engine
        self.h = hands            # the desktop-control module (tests swap in a fake)
        self.cancel = threading.Event()
        self.pending: Pending | None = None
        self.busy = threading.Lock()

    # ---- planning -------------------------------------------------------------------------------
    def plan(self, request: str) -> tuple[list[dict], str]:
        """(steps, how): rules first (instant); otherwise the local model, validated."""
        steps = plans.plan_rules(request)
        if steps:
            return steps, "rules"
        ok, _ = self.e.model.wait_available(self.e.model_wait_s)
        if not ok:
            return [], "model unavailable"
        raw = self.e.model.answer([{"role": "system", "content": plans.PLANNER_PROMPT},
                                   {"role": "user", "content": request}], max_tokens=500, fmt="json")
        raw = raw.get("text", "") if isinstance(raw, dict) else raw
        try:
            return plans.parse_model_plan(raw), "model"
        except (ValueError, json.JSONDecodeError):
            return [], "model gave no usable plan"

    # ---- running ---------------------------------------------------------------------------------
    def run(self, steps: list[dict], request: str, source: str, corr: str, on_status=None, start: int = 0,
            approved: set[int] | None = None) -> dict:
        """Execute steps[start:]. Returns {"ok", "text", "done": [...], "needs_approval"?, "failed"?}."""
        if not self.busy.acquire(blocking=False):
            return {"ok": False, "text": "I'm already doing a task. Say stop to cancel it first.", "done": []}
        self.cancel.clear()
        done: list[str] = []
        current: screen.Window | None = None
        cancelled = lambda: self.cancel.is_set() or self.e.guardian.stopped   # noqa: E731
        try:
            try:
                on_status and on_status("working")
            except OSError:
                pass
            for i in range(start, len(steps)):
                step = steps[i]
                if cancelled():
                    return self._finish(done, f"Stopped before {plans.describe(step)}.", ok=False)
                self.e.emit("agent", step=i + 1, total=len(steps), doing=plans.describe(step), correlation_id=corr)
                # where would this step act? (decides how sensitive it is)
                win = self._window_for(step, current)
                level, why = plans.sensitivity(step, win.app if win else "", win.title if win else "")
                if step["do"] in ("type", "write") and level == "ok":
                    f = self.h.focused_element() if win else {}
                    if f.get("password"):
                        level, why = "refuse", "the box in front is a password field, and I never type passwords"
                params = {"step": json.dumps(step, sort_keys=True), "window": (win.app if win else "")}
                if level == "refuse":
                    self._audit(corr, source, step, "REFUSED", why)
                    return self._finish(done, f"I won't do that: {why}.", ok=False)
                if level == "approve" and not (approved and i in approved):
                    d = self.e.guardian.decide("desk.sensitive", params, source=source, correlation_id=corr)
                    if not d.allowed:
                        self.pending = Pending(steps, i, request, corr, why, params)
                        lead = (_sentence(done) + ". ") if done else ""
                        return {"ok": False, "needs_approval": True, "done": done,
                                "text": f"{lead}Next I'd {_future(step)}, but {why}. Say or type approve to let "
                                        f"me do exactly that, or stop to cancel."}
                else:
                    d = self.e.guardian.decide("desk.step", params, source=source, correlation_id=corr)
                    if not d.allowed:
                        return self._finish(done, f"I can't do that right now: {d.reason}.", ok=False)
                try:
                    current = self._do(step, current, cancelled) or current
                except (hands.HandsError, screen.ScreenError, OSError) as err:
                    self._audit(corr, source, step, "FAILED", str(err))
                    lead = (_sentence(done) + ", but ") if done else ""
                    msg = f"{lead}I couldn't {_future(step)}: {err}." if done else f"I couldn't {_future(step)}: {err}."
                    return self._finish(done, msg[0].upper() + msg[1:], ok=False, failed=step)
                self._audit(corr, source, step, "SUCCEEDED", current.title if current else "")
                done.append(plans.describe(step))
            if cancelled():
                return self._finish(done, "Stopped.", ok=False)
            return self._finish(done, "Done. " + _sentence(done) + "." if done else "Nothing to do.", ok=True)
        finally:
            self.busy.release()

    def _finish(self, done, text, ok, failed=None) -> dict:
        out = {"ok": ok, "text": text, "done": done}
        if failed:
            out["failed"] = failed
        return out

    def _audit(self, corr, source, step, result, note):
        self.e.store.audit(decision="EXECUTED", correlation_id=corr, source=source, operation="desk." + step["do"],
                           target=json.dumps(step)[:500], result=result, error=None if result == "SUCCEEDED" else note)

    def _window_for(self, step: dict, current):
        do = step["do"]
        if do in ("open_app", "open_url", "search", "play_youtube", "volume", "media", "wait"):
            return None
        if do in ("switch",) or (do == "window" and step.get("window")):
            return self.h.find_window(step.get("window", ""))
        try:
            if current and any(w.hwnd == current.hwnd for w in self.h.windows()):
                return current
            return self.h.target()
        except screen.ScreenError:
            return None

    def _do(self, step: dict, current, cancelled):
        do = step["do"]
        if do == "open_app":
            return self.h.open_app(step["app"], cancelled=cancelled)
        if do == "open_url":
            return self.h.open_url(step["url"], cancelled=cancelled)
        if do == "search":
            r = self.h.search(step["query"], step.get("site", "google"), cancelled=cancelled)
            return self.h.find_window(r["window"]) or current
        if do == "play_youtube":
            r = self.h.play_youtube(step["query"], cancelled=cancelled)
            if not r.get("played"):
                raise hands.HandsError("I opened YouTube's results but couldn't start a video; pick one there")
            return current
        if do in ("type", "write", "press", "scroll"):
            w = self._front(current)
            if do == "type":
                self.h.type_text(step["text"], cancelled)
            elif do == "write":
                text = self._compose(step["prompt"])
                if cancelled():
                    return w
                self.h.focus(w.hwnd)
                self.h.type_text(text, cancelled, cps=120)
            elif do == "press":
                self.h.press(step["keys"])
            else:
                self.h.scroll(step["direction"])
            return w
        if do == "click":
            w = current if current and any(x.hwnd == current.hwnd for x in self.h.windows()) else self.h.target()
            self.h.click(step["target"], w)
            return w
        if do == "switch":
            w = self.h.find_window(step["window"])
            if not w:
                raise hands.HandsError(f"there's no open window called {step['window']!r}")
            if not self.h.focus(w.hwnd):
                raise hands.HandsError(f"Windows didn't let me bring {w.title!r} to the front")
            return w
        if do == "window":
            w = self.h.find_window(step["window"]) if step.get("window") else self._target(current)
            if not w:
                raise hands.HandsError(f"there's no open window called {step.get('window')!r}")
            self.h.window_op(step["op"], w)
            return None if step["op"] in ("close", "minimize") else w
        if do == "volume":
            self.h.volume(step["op"])
            return current
        if do == "media":
            self.h.media(step["op"])
            return current
        if do == "wait":
            t0 = time.time()
            while time.time() - t0 < step["seconds"] and not cancelled():
                time.sleep(0.1)
            return current
        raise hands.HandsError(f"unknown step {do}")

    def _target(self, current):
        if current and any(w.hwnd == current.hwnd for w in self.h.windows()):
            return current
        return self.h.target()

    def _front(self, current):
        w = self._target(current)
        if self.h.is_elevated(w.hwnd) and not self.h._self_elevated():
            raise hands.HandsError(f"{w.app} is running as administrator, so Windows won't let me type into it")
        if not self.h.focus(w.hwnd):
            raise hands.HandsError(f"Windows didn't let me bring {w.title!r} to the front")
        time.sleep(0.15)
        return w

    def _compose(self, prompt: str) -> str:
        ok, why = self.e.model.wait_available(self.e.model_wait_s)
        if not ok:
            raise hands.HandsError("my AI model isn't running, so I can't write that")
        text = self.e.model.answer([
            {"role": "system", "content": "Write exactly what is asked, ready to be typed into a document. "
                                          "Plain text only: no title line unless asked, no markdown, no "
                                          "preamble like 'Here is', at most 250 words."},
            {"role": "user", "content": f"Write {prompt}."}], max_tokens=600)
        text = text.get("text", "") if isinstance(text, dict) else text
        text = "\n".join(line.rstrip() for line in (text or "").strip().strip("`").splitlines())
        if not text:
            raise hands.HandsError("my AI model returned nothing to write")
        return text


def _future(step: dict) -> str:
    d = plans.describe(step)
    for past, now in (("opened", "open"), ("searched", "search"), ("played", "play"), ("typed", "type"),
                      ("wrote", "write"), ("pressed", "press"), ("clicked", "click"), ("switched", "switch"),
                      ("minimized", "minimize"), ("maximized", "maximize"), ("closed", "close"),
                      ("scrolled", "scroll"), ("turned", "turn"), ("toggled", "toggle"), ("skipped", "skip"),
                      ("went", "go"), ("waited", "wait")):
        if d.startswith(past):
            return now + d[len(past):]
    return d


def _sentence(done: list[str]) -> str:
    if not done:
        return ""
    s = done[0] if len(done) == 1 else ", ".join(done[:-1]) + " and " + done[-1]
    return "I " + s
