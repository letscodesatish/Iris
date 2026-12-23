"""Engine: OBSERVE -> UNDERSTAND -> PLAN -> AUTHORIZE -> ACT -> VERIFY -> LEARN for one command."""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from pathlib import Path

from . import control, profile, research, screen
from .agent import Agent
from .config import Config, DATA_DIR, load_config, now_local
from .cortex import Intent, LocalModel, parse, persona
from .guardian import Guardian
from .memory import Memory
from .store import Store, new_id
from .tasks import ACTIVE, Tasks


class Engine:
    def __init__(self, cfg: Config | None = None, db_path: Path | str | None = None):
        self.cfg = cfg or load_config()
        self.store = Store(db_path or DATA_DIR / "iris.db")
        self.memory = Memory(self.store)
        self.tasks = Tasks(self.store)
        self.guardian = Guardian(self.store, self.cfg)
        self.model = LocalModel(self.cfg.OLLAMA_URL, self.cfg.LOCAL_MODEL)
        self.events: deque[dict] = deque(maxlen=200)   # recent UI events, bounded
        self._seq = 0
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.last_model_latency_ms: int | None = None
        self._learn_lock = threading.Lock()
        self._learners: list[threading.Thread] = []
        self._closed = False
        self.last_web: dict[str, str | None] = {}   # channel -> tool used for the previous answer, if any
        self.model_wait_s = 12.0   # how long a question waits for Ollama to come up before giving up
        # Short rolling conversation per channel, so follow-up questions ("and what about…") make sense.
        self.history: dict[str, deque] = {"voice": deque(maxlen=12), "chat": deque(maxlen=16)}
        self.agent = Agent(self)                     # desktop tasks (iris/agent.py)
        # Recover: anything left RUNNING/VERIFYING by a crash is not silently re-run.
        for t in self.tasks.list(("RUNNING", "VERIFYING")):
            self.tasks.move(t["id"], "FAILED", "interrupted by restart", error="process restarted mid-task")

    # ---- event feed for the overlay -------------------------------------------------------------
    def emit(self, kind: str, **payload) -> None:
        with self._lock:
            self._seq += 1
            self.events.append({"seq": self._seq, "kind": kind, "at": time.time(), **payload})

    def events_since(self, seq: int) -> list[dict]:
        with self._lock:
            return [e for e in self.events if e["seq"] > seq]

    # ---- main entry ------------------------------------------------------------------------------
    def handle(self, text: str, *, source: str = "owner.text", on_delta=None, on_status=None) -> dict:
        """on_delta(str) receives answer text as it is generated (deep route only); it may raise to cancel.
        on_status(str) hears progress such as "searching" (an internet lookup is under way)."""
        corr = new_id("corr")
        intent = parse(text)
        intent.raw, intent.source = text, source
        self.emit("command", text=text, route=intent.route, action=intent.action, correlation_id=corr)
        if intent.action == "control.stop":
            self.agent.cancel.set()
            self.agent.pending = None
            self.guardian.emergency_stop(source)
            n = self.tasks.cancel_all_active("emergency stop")
            self.emit("stopped", cancelled=n)
            return self._reply(corr, "Stopped. All queued and running work is cancelled.", intent, ok=True,
                               level=1, extra={"cancelled": n})
        if intent.action == "control.hush":       # "stop": stop talking and any desktop task, nothing else
            busy = self.agent.busy.locked() or self.agent.pending is not None
            self.agent.cancel.set()
            self.agent.pending = None
            return self._reply(corr, "Okay, stopped." if not busy else "Okay, I've stopped the task.", intent,
                               ok=True, level=1, extra={"hush": True})
        if intent.action == "control.approve":
            return self.approve_pending(source, corr=corr, on_status=on_status, on_delta=on_delta)
        if intent.action == "control.resume":
            try:
                self.guardian.resume(source)
            except PermissionError as e:
                return self._reply(corr, str(e), intent, ok=False)
            self.emit("resumed")
            return self._reply(corr, "Resumed. Ready.", intent, ok=True, level=1)

        decision = self.guardian.decide(intent.action, intent.args, source=source, correlation_id=corr)
        if not decision.allowed:
            msg = ("That needs your explicit approval first: " if decision.needs_approval else "Not allowed: ") \
                  + decision.reason
            if self.guardian.stopped:
                msg = ("The emergency stop is on, so I've paused everything. "
                       "Say \"Iris, resume\" or type resume, and I'll carry on.")
            if decision.needs_approval and source.startswith("owner."):
                msg += ". Say or type 'approve' to allow exactly this once."
                self._pending = (intent, corr)
            return self._reply(corr, msg, intent, ok=False, extra={"needs_approval": decision.needs_approval})
        return self._execute(intent, corr, source, on_delta, on_status)

    def reset_conversation(self, channel: str) -> None:
        if channel in self.history:
            self.history[channel].clear()
        self.last_web.pop(channel, None)

    def approve_pending(self, source: str = "owner.ui", corr: str | None = None, on_status=None,
                        on_delta=None) -> dict:
        p = self.agent.pending
        if p is not None:                          # a desktop task paused before a sensitive step
            self.agent.pending = None
            if p.expired:
                return {"ok": False, "text": "That approval request has expired. Ask me again if you still want it."}
            self.guardian.grant("desk.sensitive", p.params, granted_by=source, ttl_s=120)
            intent = Intent("agent", "agent.run", {"request": p.request}, "Desktop task (approved step)")
            intent.raw, intent.source = p.request, source
            return self._agent_result(intent, p.corr, source, p.steps, "approved",
                                      self.agent.run(p.steps, p.request, source, p.corr, on_status, start=p.index,
                                                     approved={p.index}), on_delta)
        pending = getattr(self, "_pending", None)
        if not pending:
            return {"ok": False, "text": "Nothing is waiting for approval."}
        intent, corr = pending
        self._pending = None
        self.guardian.grant(intent.action, intent.args, granted_by=source, ttl_s=300)
        d = self.guardian.decide(intent.action, intent.args, source=source, correlation_id=corr)
        if not d.allowed:
            return self._reply(corr, f"Still not allowed: {d.reason}", intent, ok=False)
        return self._execute(intent, corr, source)

    # ---- execution ---------------------------------------------------------------------------------
    def _execute(self, intent: Intent, corr: str, source: str, on_delta=None, on_status=None) -> dict:
        a, args = intent.action, intent.args
        if a == "memory.read":
            hits = self.memory.current(args["query"]) or self.memory.find(args["query"])
            if not hits:
                # Not a stored fact by that name: let the model answer with everything it knows about the owner
                # (it may be phrased differently, or be a question about the owner rather than a fact lookup).
                return self._reason(Intent("deep", "reason.local", {"prompt": intent.raw or args["query"]}, "Answer"),
                                    corr, source, on_delta, on_status)
            lines = [f"{h['subject']}: {h['content']}" + ("" if h["status"] == "confirmed" else f" ({h['status']})")
                     for h in hits[:5]]
            return self._reply(corr, "; ".join(lines), intent, ok=True, level=1,
                               visual={"type": "facts", "title": args["query"], "items": lines})
        if a == "memory.list":
            facts = self.profile_facts()
            if not facts:
                return self._reply(corr, "I don't know anything about you yet. Tell me things like your name, your "
                                   "college or what you like, and I'll remember them.", intent, ok=True)
            lines = [f"{f['subject']}: {f['content']}" for f in facts]
            spoken = "Here's what I know about you. " + "; ".join(lines[:12]) + "."
            return self._reply(corr, spoken if source == "owner.voice" else
                               "Here's what I know about you (stored only on this laptop):\n\n" +
                               "\n".join(f"- **{f['subject']}**: {f['content']}" for f in facts) +
                               "\n\nSay \"forget <thing>\" or \"correct <thing> to …\" to change any of it.",
                               intent, ok=True, level=1, visual={"type": "facts", "title": "About you", "items": lines})
        if a in ("memory.write", "memory.correct") and profile.is_secret(args["subject"], args["content"]):
            return self._reply(corr, "I don't store passwords, PINs, OTPs or card, bank, Aadhaar or PAN numbers. "
                               "Keep those in a password manager.", intent, ok=False)
        if a == "memory.write":
            rec = self.memory.remember(args["subject"], args["content"], source=source)
            return self._reply(corr, f"Noted: {rec['subject']} is {rec['content']}.", intent, ok=True, level=1)
        if a == "memory.correct":
            rec = self.memory.correct(args["subject"], args["content"], source=source)
            n = len((rec.get("supersedes") or "").split(",")) if rec.get("supersedes") else 0
            return self._reply(corr, f"Corrected {rec['subject']} to {rec['content']}"
                               + (f" (replaces {n} earlier record{'s' if n != 1 else ''})." if n else "."),
                               intent, ok=True, level=1)
        if a == "memory.delete":
            n = self.memory.forget(args["subject"])
            return self._reply(corr, f"Forgot {n} record(s) about {args['subject']}.", intent, ok=True)
        if a == "task.create":
            t = self.tasks.create(args["objective"], trigger=source, correlation_id=corr)
            return self._reply(corr, f"Added task: {t['objective']}.", intent, ok=True, level=1)
        if a == "briefing.show":
            b = self.briefing()
            return self._reply(corr, b["spoken"], intent, ok=True, level=2, visual={"type": "mission", **b})
        if a == "app.launch":
            return self._launch(intent, corr, source)
        if a == "agent.run":
            return self._agent(intent, corr, source, on_delta, on_status)
        if a == "reason.local":
            return self._reason(intent, corr, source, on_delta, on_status)
        return self._reply(corr, f"No executor for {a}.", intent, ok=False)

    def _agent(self, intent: Intent, corr: str, source: str, on_delta=None, on_status=None) -> dict:
        request = intent.args["request"]
        steps, how = self.agent.plan(request)
        if not steps:            # not something the hands can do: answer it as a question instead
            reason = Intent("deep", "reason.local", {"prompt": request}, "Answer")
            reason.raw, reason.source = request, source
            return self._reason(reason, corr, source, on_delta, on_status)
        r = self.agent.run(steps, request, source, corr, on_status)
        return self._agent_result(intent, corr, source, steps, how, r, on_delta)

    def _agent_result(self, intent, corr, source, steps, how, r, on_delta) -> dict:
        channel = "voice" if source == "owner.voice" else "chat"
        self.history[channel].append({"role": "user", "content": intent.args.get("request", "")})
        self.history[channel].append({"role": "assistant", "content": r["text"]})
        if on_delta:             # streamed clients (voice) speak deltas: send the outcome as one
            try:
                on_delta(r["text"])
            except Exception:    # noqa: BLE001 - client went away; the reply is still returned
                pass
        return self._reply(corr, r["text"], intent, ok=r["ok"], level=2,
                           extra={"agent": {"steps": steps, "done": r["done"], "planned_by": how},
                                  "needs_approval": bool(r.get("needs_approval"))})

    def _launch(self, intent: Intent, corr: str, source: str) -> dict:
        app = intent.args["app"]
        if app.lower() not in self.cfg.APP_ALLOWLIST:   # any other installed app: the agent finds and opens it
            ag = Intent("agent", "agent.run", {"request": intent.raw or f"open {app}"}, f"Open {app}")
            ag.raw, ag.source = intent.raw, source
            steps = [{"do": "open_app", "app": app}]
            return self._agent_result(ag, corr, source, steps, "rules",
                                      self.agent.run(steps, ag.args["request"], source, corr), None)
        task = self.tasks.create(intent.objective, trigger=source, action="app.launch", args=intent.args,
                                 correlation_id=corr, priority=2)
        self.tasks.move(task["id"], "PLANNED")
        self.tasks.move(task["id"], "RUNNING")
        self.emit("task", id=task["id"], state="RUNNING", objective=intent.objective)
        try:
            res = control.launch_app(app, self.cfg.APP_ALLOWLIST, cancelled=lambda: self.guardian.stopped)
        except control.LaunchError as e:
            self.tasks.move(task["id"], "FAILED", str(e), error=str(e))
            self.store.audit(decision="EXECUTED", correlation_id=corr, operation="app.launch", target=app,
                             result="FAILED", error=str(e))
            return self._reply(corr, str(e) + ".", intent, ok=False, extra={"task_id": task["id"]})
        self.tasks.move(task["id"], "VERIFYING")
        if res.get("verified"):
            self.tasks.move(task["id"], "SUCCEEDED", "window observed", result=res)
            self.store.audit(decision="EXECUTED", correlation_id=corr, operation="app.launch", target=app,
                             result="SUCCEEDED", evidence=res)
            return self._reply(corr, f"{app.title()} is open.", intent, ok=True, level=2,
                               extra={"task_id": task["id"], "evidence": res})
        self.tasks.move(task["id"], "FAILED", res.get("reason", ""), error=res.get("reason"))
        self.store.audit(decision="EXECUTED", correlation_id=corr, operation="app.launch", target=app,
                         result="UNVERIFIED", evidence=res)
        return self._reply(corr, f"I started {app}, but couldn't confirm its window ({res.get('reason')}).",
                           intent, ok=False, extra={"task_id": task["id"], "evidence": res})

    def _reason(self, intent: Intent, corr: str, source: str = "owner.text", on_delta=None, on_status=None) -> dict:
        ok, why = self.model.wait_available(self.model_wait_s)
        if not ok:
            return self._reply(corr, "My AI model isn't running right now, so I can't answer that. I'm trying to start "
                               "Ollama; please ask again in a few seconds. Commands like opening apps still work.",
                               intent, ok=False, extra={"degraded": True, "reason": why})
        channel = "voice" if source == "owner.voice" else "chat"
        self.emit("thinking", correlation_id=corr, provider="ollama:" + self.model.model)
        prompt = intent.args["prompt"]
        now = now_local(self.cfg).strftime("%A %d %B %Y, %I:%M %p")
        system = persona(channel, now, self.cfg.VOICE_REPLY_WORDS)
        system += profile.prompt_block(self.profile_facts())
        history = list(self.history[channel])
        user = {"role": "user", "content": prompt}
        max_tokens = 220 if channel == "voice" else 900
        say = on_delta or (lambda _piece: None)
        t0 = time.perf_counter()
        parts: list[str] = []
        sources: list[dict] = []
        web_used, web_error = None, None
        if profile.shares_secret(prompt):
            # Not sent to the model and not kept in the conversation.
            return self._reply(corr, "Please don't tell me passwords, PINs, OTPs or card, bank, Aadhaar or PAN "
                               "numbers: I won't keep them. A password manager is the safe place for those.",
                               intent, ok=True, extra={"secret_refused": True})
        if research.is_read_aloud(prompt):
            return self._read_aloud(intent, corr, source, channel, prompt, say, on_status)
        if research.is_screen_question(prompt):
            return self._screen_answer(intent, corr, source, channel, prompt, system, now, history, user,
                                       max_tokens, say, on_status)
        try:
            call = self._forced_lookup(prompt, history, channel) if self.cfg.WEB_ACCESS else None
            if call is None:
                tools = research.TOOLS if self.cfg.WEB_ACCESS else None
                hint = research.TOOL_HINT if tools else ""
                call = self._answer_or_lookup([{"role": "system", "content": system + hint}, *history, user],
                                              max_tokens, tools, prompt, parts, say)
            if call is not None:
                name, args, *meant = call
                question = meant[0] if meant else prompt
                web_used = {"tool": name, **args}
                if on_status:
                    on_status("searching")
                self.emit("searching", correlation_id=corr, tool=name, args=args)
                try:
                    found, sources = research.run_tool(name, args, channel)
                    system += research.WEB_RULES
                    # Results go right next to the question: a 4B model follows them far better there than in the
                    # system prompt (it kept "correcting" fresh results from its 2024 memory).
                    ask = {"role": "user", "content": research.with_results(question, found, now, channel)}
                except Exception as e:  # offline, every source refused, place not found...
                    web_error = str(e)
                    system += research.SEARCH_FAILED
                    ask = user
                # The web text takes room in the 4K context, so only the last exchange of history comes along.
                for piece in self.model.stream([{"role": "system", "content": system}, *history[-2:], ask], max_tokens):
                    parts.append(piece)
                    say(piece)                 # raises if the listener went away -> generation stops
        except Exception as e:  # network / timeout / listener gone
            if not parts:
                return self._reply(corr, f"The local model failed: {e}", intent, ok=False, extra={"degraded": True})
        text = "".join(parts).strip() or "(no answer)"
        latency = round((time.perf_counter() - t0) * 1000)
        self.last_model_latency_ms = latency
        self.history[channel].append(user)
        self.history[channel].append({"role": "assistant", "content": text})
        self.last_web[channel] = web_used["tool"] if web_used else None
        self._learn_later(prompt, source, corr)
        extra = {"latency_ms": latency, "provider": "ollama:" + self.model.model, "cost_inr": 0}
        if web_used:
            extra.update(web=web_used, sources=sources[:6], web_error=web_error)
        return self._reply(corr, text, intent, ok=True, level=2, extra=extra)

    # ---- the owner's profile -------------------------------------------------------------------------
    def _known(self, *subjects: str) -> str:
        for sub in subjects:
            live = self.memory.current(sub)
            if live:
                return live[0]["content"]
        return ""

    def profile_facts(self, limit: int = 60) -> list[dict]:
        return [f for f in self.memory.all_live(limit) if f["status"] == "confirmed"]

    def _learn_later(self, message: str, source: str, corr: str) -> None:
        """Pull personal facts out of the owner's message in the background (after the answer, so it never slows
        a reply). Only the owner's own words are learned from: never web pages, the screen or other sources."""
        if not self.cfg.LEARN_ABOUT_ME or source not in ("owner.voice", "owner.text") or not profile.mentions_self(message):
            return
        if self._closed:
            return
        t = threading.Thread(target=self.learn_from, args=(message, source, corr), daemon=True)
        self._learners = [x for x in self._learners if x.is_alive()] + [t]
        t.start()

    def close(self, wait_s: float = 10) -> None:
        """Let background learning finish (it writes to the database), then close the database."""
        self._closed = True
        for t in list(self._learners):
            t.join(wait_s)
        self.store.close()

    def learn_from(self, message: str, source: str, corr: str | None = None) -> list[tuple[str, str]]:
        with self._learn_lock:
            if self._closed:
                return []
            try:
                found = profile.extract(self.model, message, self.profile_facts())
            except Exception:
                found = []
            saved = []
            if not found and profile.asked_to_remember(message):
                # "…, remember this": the owner wants it kept even if no neat fact could be pulled out.
                note = profile.as_note(message)
                if note and not profile.is_secret("note", note):
                    rec = self.memory.remember("note", note, source=source + ".learned")
                    saved.append((rec["subject"], rec["content"]))
            for subject, value in found:
                live = self.memory.current(subject)
                if live and live[0]["content"].strip().lower() == value.lower():
                    continue                                       # already known
                rec = (self.memory.correct if live else self.memory.remember)(subject, value, source=source + ".learned")
                saved.append((rec["subject"], rec["content"]))
            if saved:
                self.store.audit(decision="ALLOW", correlation_id=corr, source=source, operation="memory.learn",
                                 target=", ".join(s for s, _ in saved))
                self.emit("learned", correlation_id=corr, facts=[{"subject": s, "content": c} for s, c in saved])
            return saved

    # ---- the screen ------------------------------------------------------------------------------------
    def _screen_answer(self, intent, corr, source, channel, prompt, system, now, history, user, max_tokens, say, on_status):
        decision = self.guardian.decide("screen.read", {}, source=source, correlation_id=corr)
        if not decision.allowed:
            return self._reply(corr, "I can only read the screen when you ask me to.", intent, ok=False)
        if on_status:
            on_status("looking")
        self.emit("looking", correlation_id=corr)
        t0 = time.perf_counter()
        try:
            # A browser page or document: the whole article (what "summarise this" means), not just what's visible.
            seen = screen.read_screen(5000, whole_page=not research.visible_only(prompt))
        except screen.ScreenError as e:
            return self._reply(corr, f"I couldn't read your screen: {e}.", intent, ok=False, extra={"screen_error": str(e)})
        if not seen["text"].strip():
            return self._reply(corr, f"I looked at {seen['title']}, but couldn't find any text on it.", intent, ok=False)
        # Screen text stays on this laptop: no web tools in this answer, and it isn't kept in the history.
        ask = {"role": "user", "content": research.with_screen(prompt, seen, now, channel)}
        parts: list[str] = []
        try:
            for piece in self.model.stream([{"role": "system", "content": system + research.SCREEN_RULES},
                                            *history[-2:], ask], max_tokens):
                parts.append(piece)
                say(piece)
        except Exception as e:
            if not parts:
                return self._reply(corr, f"The local model failed: {e}", intent, ok=False, extra={"degraded": True})
        text = "".join(parts).strip() or "(no answer)"
        self.history[channel].append(user)
        self.history[channel].append({"role": "assistant", "content": text})
        self.last_web[channel] = None
        latency = round((time.perf_counter() - t0) * 1000)
        self.last_model_latency_ms = latency
        return self._reply(corr, text, intent, ok=True, level=2,
                           extra={"latency_ms": latency, "provider": "ollama:" + self.model.model, "cost_inr": 0,
                                  "screen": {"app": seen["app"], "title": seen["title"][:120], "read_ms": seen["ms"],
                                             "source": seen.get("source")}})

    def _read_aloud(self, intent, corr, source, channel, prompt, say, on_status):
        """Read the main text of the owner's window out word for word: straight from OCR to the voice, never
        through the model, so nothing is reworded or left out."""
        decision = self.guardian.decide("screen.read", {}, source=source, correlation_id=corr)
        if not decision.allowed:
            return self._reply(corr, "I can only read the screen when you ask me to.", intent, ok=False)
        if on_status:
            on_status("reading")
        self.emit("reading", correlation_id=corr)
        try:
            seen = screen.read_screen(self.cfg.READ_ALOUD_CHARS, main_only=True,
                                      whole_page=not research.visible_only(prompt))
        except screen.ScreenError as e:
            return self._reply(corr, f"I couldn't read your screen: {e}.", intent, ok=False, extra={"screen_error": str(e)})
        text = seen["text"].replace("[…the rest of the window was cut off]", "That's as much as I can read at once. "
                                    "Scroll down and ask me again for the rest.").strip()
        if not text:
            return self._reply(corr, f"I couldn't find any text to read in {seen['title']}.", intent, ok=False)
        try:
            for para in text.split("\n\n"):
                say(para + "\n\n")           # the voice speaks each sentence as it arrives; "Iris, stop" ends it
        except Exception:
            pass                               # listener gone (interrupted): stop sending
        # Only a marker goes into the conversation: the text itself isn't kept.
        self.history[channel].append({"role": "user", "content": prompt})
        self.history[channel].append({"role": "assistant", "content": f"(I read out the text of the window \"{seen['title'][:80]}\".)"})
        self.last_web[channel] = None
        return self._reply(corr, text, intent, ok=True, level=2,
                           extra={"read_aloud": True, "cost_inr": 0,
                                  "screen": {"app": seen["app"], "title": seen["title"][:120], "read_ms": seen["ms"],
                                             "source": seen.get("source")}})

    def _forced_lookup(self, prompt: str, history: list[dict], channel: str = "chat"):
        """Questions that clearly need fresh information go straight to the right source."""
        last = self.last_web.get(channel)
        if last and history and research.is_follow_up(prompt):
            # A follow-up to a web answer ("and in Mumbai?", "how old is he?") is looked up again: answering it
            # from the previous results invented numbers for the wrong city in testing.
            # The third item is the question as it should be answered: "and in Mumbai?" alone made the model
            # answer about the previous city.
            if last == "get_weather":
                place = research.weather_place(prompt)
                if place:
                    return "get_weather", {"place": place}, f"What's the weather in {place}?"
            query = self._search_query(prompt, history)
            return "web_search", {"query": query}, f"{prompt} (meaning: {query})"
        if research.is_weather(prompt):
            place = research.weather_place(prompt, self.cfg.HOME_CITY or self._known("city", "hometown"))
            return ("get_weather", {"place": place}) if place else None    # no place: the model asks which city
        if research.is_news(prompt):
            return ("get_news", {"topic": research.news_topic(prompt)})
        if research.needs_web(prompt):
            return ("web_search", {"query": self._search_query(prompt, history)})
        return None

    def _search_query(self, prompt: str, history: list[dict]) -> str:
        """A follow-up like "and in Mumbai?" only makes sense with the conversation; ask the model to rewrite it."""
        if not history or not research.is_follow_up(prompt):
            return research.as_query(prompt)
        earlier = [m["content"] for m in history if m["role"] == "user"][-2:]
        fallback = research.as_query(" ".join(earlier[-1:] + [prompt]))
        convo = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-4:])
        try:
            q = self.model.answer([{"role": "user", "content": research.REWRITE.format(convo=convo, last=prompt)}],
                                  max_tokens=24)["text"]
            q = q.strip().strip('"').splitlines()[0].strip() if q.strip() else ""
        except Exception:
            return fallback
        # The model sometimes answers instead of rewriting: a query is short and isn't a sentence.
        if not q or len(q.split()) > 12 or q.endswith(".") or ". " in q:
            return fallback
        return q[:200]

    def _answer_or_lookup(self, messages, max_tokens, tools, prompt, parts, say):
        """Stream the model's own answer, or return (tool, args) if it asks to look something up. The first
        sentence is held back briefly so an "as of my last update…" answer can be replaced by a search."""
        held, released = "", False
        for kind, *rest in self.model.events(messages, max_tokens, tools):
            if kind == "tool":
                if rest[0] in ("web_search", "get_weather", "get_news"):
                    return rest[0], dict(rest[1])
                continue
            piece = rest[0]
            if released:
                parts.append(piece)
                say(piece)
                continue
            held += piece
            if tools and research.DOUBT.search(held):
                return "web_search", {"query": research.as_query(prompt)}
            if len(held) >= 160 or (len(held) >= 60 and re.search(r"[.!?](\s|$)", held)):
                released = True
                parts.append(held)
                say(held)
        if not released and held:
            if tools and research.DOUBT.search(held):
                return "web_search", {"query": research.as_query(prompt)}
            parts.append(held)
            say(held)
        return None

    def _reply(self, corr, text, intent: Intent, *, ok: bool, level: int = 1, visual=None, extra=None) -> dict:
        out = {"ok": ok, "text": text, "route": intent.route, "action": intent.action,
               "correlation_id": corr, "motion_level": level if ok else 1,
               "input": getattr(intent, "raw", None), "source": getattr(intent, "source", None)}
        if visual:
            out["visual"] = visual
        if extra:
            out.update(extra)
        self.emit("reply", **{k: v for k, v in out.items() if k != "evidence"})
        return out

    # ---- briefing ----------------------------------------------------------------------------------
    def briefing(self) -> dict:
        now = now_local(self.cfg)
        hh = now.hour
        greet = "Good morning" if hh < 12 else "Good afternoon" if hh < 17 else "Good evening"
        p_start, p_end = self.cfg.PERSONAL_TIME.split("-")
        hm = now.strftime("%H:%M")
        in_personal = p_start <= hm < p_end
        open_tasks = self.tasks.list(("QUEUED", "PLANNED", "WAITING_FOR_APPROVAL", "BLOCKED"))
        ok, why = self.model.available()
        services = {
            "core": "ready",
            "memory": "ready",
            "local_model": (f"installed, last answer {self.last_model_latency_ms / 1000:.0f} s"
                            if ok and self.last_model_latency_ms else
                            "installed, speed unmeasured" if ok else f"unavailable: {why}"),
            "voice": self.voice_status(),
            "gmail/calendar/youtube": "not connected",
        }
        priorities = [t["objective"] for t in open_tasks[:3]]
        spoken = f"{greet}. It's {now.strftime('%I:%M %p').lstrip('0')}. "
        if in_personal:
            spoken += "This is your personal time, so I'll keep it short. "
        if priorities:
            spoken += f"You have {len(open_tasks)} open task{'s' if len(open_tasks) != 1 else ''}. First: {priorities[0]}."
        else:
            spoken += "No open tasks are recorded. Mail and calendar aren't connected yet, so I can't see outside commitments."
        return {"greeting": greet, "time": now.isoformat(timespec="minutes"), "date": now.strftime("%A, %d %B"),
                "priorities": priorities, "open_task_count": len(open_tasks), "services": services,
                "personal_time": in_personal, "spoken": spoken}

    def voice_heartbeat(self, state: str, **info) -> None:
        prev = getattr(self, "_voice", {}).get("state")
        # merge order matters: fresh state and timestamp must win over the previous record
        self._voice = {**getattr(self, "_voice", {}), **info, "state": state, "at": time.time()}
        if state != prev or "heard" in info:
            self.emit("voice", state=state, **{k: v for k, v in info.items() if k == "heard"})

    def voice_status(self) -> str:
        v = getattr(self, "_voice", None)
        if not v or time.time() - v["at"] > 15:
            return "not running"
        return f"{v['state']} ({v.get('tier', 'local')}: {v.get('stt', '?')} + {v.get('tts', '?')})"

    def state(self) -> dict:
        return {"stopped": self.guardian.stopped, "presence": self.cfg.PRESENCE_MODE,
                "autonomy": self.cfg.AUTONOMY_MODE, "reduced_motion": self.cfg.REDUCED_MOTION,
                "active_tasks": len(self.tasks.list(ACTIVE)), "uptime_s": round(time.time() - self.started_at),
                "pending_approval": bool(getattr(self, "_pending", None)),
                "voice": self.voice_status().split(" (")[0]}
