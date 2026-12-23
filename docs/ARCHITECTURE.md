# Architecture (slice 1)

```
 overlay/ (Electron)                         iris/ (Python, stdlib)  
 ┌───────────────────────┐  loopback HTTP   ┌───────────────────────────────────────────┐
 │ renderer (sandboxed)  │  + per-install   │ server.py  127.0.0.1:47821, token, 16 KB cap │
 │  Iris core, panels,   │◄── IPC ──► main ─┼─► engine.py  OBSERVE→PLAN→AUTHORIZE→ACT→VERIFY│
 │  sfx, SAPI fallback   │   (token lives   │    ├ cortex.py   fast regex intents / Ollama │
 └───────────────────────┘    in main only) │    ├ guardian.py action registry, approvals,  │
   global hotkeys: summon / STOP / hide     │    │             trust, spend cap, e-stop     │
                                            │    ├ control.py  allow-listed launch + window │
                                            │    │             verification (EnumWindows)   │
                                            │    ├ memory.py   provenance, supersession     │
                                            │    └ tasks.py    state machine, idempotency   │
                                            │ store.py  SQLite WAL: tasks, task_events,      │
                                            │           memory, approvals, audit             │
                                            └───────────────────────────────────────────┘
```

Every request carries a correlation id through command, permission decision, task events, audit and reply.
Sources `owner.*` / `system.schedule` are trusted; anything else (mail, web, model output, unknown clients)
can only trigger read-risk actions. The emergency stop is handled before routing and needs no model.

Module mapping to the spec: CORTEX=cortex+engine, MEMORY=memory, CONTROL=control, GUARDIAN=guardian,
AVIE=overlay. VISION, VOICE, DISCIPLINE, NEXUS, CLOUD, RESEARCH, PREDICT: not started.
