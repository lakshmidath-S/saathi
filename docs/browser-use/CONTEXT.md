# CONTEXT — Integrating browser-use into Saathi

**Audience:** the AI coding agent working in the Saathi repo (`feat/saathi-desktop-interface` or a branch from it).

**Read at the start of EVERY session, in this order:**
`CONTEXT.md` → `EVIDENCE.md` → `DECISIONS.md` → `TRACKER.md` → the `BUILD.md` entry for the current task. Then run `python docs/browser-use/verify_evidence.py --saathi-root .`. If anything FAILS, stop and report.

These files are the source of truth. Do not rely on memory of earlier sessions or on guesses about libraries.

---

## 1. Direction (changed)

The team **dropped the vault**. The product is now a **general browser agent**: the user types a command and the agent navigates and executes it. Examples: "fill the Aadhaar/PAN form", "play a song on YouTube". Saathi is the group's final-year project, delivered as a desktop app (Python backend + web UI, Playwright), with models served by Ollama workers on a LAN or locally.

The agent we integrate is **browser-use** (`github.com/browser-use/browser-use`), pinned to **1.0.12**.

## 2. The problem we are solving

**Saathi cannot tell when an action, or a whole task, is finished.** Evidence:

- Success exists only as: a portal confirmation receipt, the LLM saying `finish`, or hitting the step limit (S-02). A command like "play a song" has no receipt, so it relies on the model's claim.
- "Action finished" means DOM-ready plus a fixed 250 ms (S-04). Nothing checks that the action had its intended effect (S-03).
- The model cannot navigate to another site or wait, because those tools exist in the executor but not in its schema (S-05b). This is the second reason general commands fail.

## 3. Target architecture

**Saathi = shell + referee. browser-use = hands.**

```
 Web UI (unchanged)  ◄── WebSocket: TaskState JSON (S-11c, S-12)
        │ REST
 ┌──────▼───────────────────────────────────────────────┐
 │ TaskOrchestrator (public contract unchanged)          │
 │   engine = LegacyEngine | BrowserUseEngine  (flag)    │
 │                                                       │
 │ BrowserUseEngine                                      │
 │   ├─ launches Chromium (Playwright, debug port)       │
 │   ├─ Agent(task, llm, browser=Browser(cdp_url=...),   │
 │   │        tools=[request_handoff], judge=...)        │
 │   │      runs as an asyncio task  (B-02, B-06)        │
 │   ├─ log handler on 'browser_use' → steps to UI (B-05)│
 │   ├─ read-only observer: screenshot/url/title → UI    │
 │   ├─ request_handoff tool → _wait_for_handoff (S-14)  │
 │   └─ CompletionReferee: agent + judge + verifier      │
 └──────────────────────────────────────────────────────┘
```

Key consequences of browser-use 1.0 (all in EVIDENCE.md):

- No step hooks, no pause/resume (B-02, B-05, B-06). Progress comes from a log handler; stop = cancel; "resume after handoff" = a fresh `Agent` on the same browser (`keep_alive`, U-07).
- The model acts by writing Python as the user (B-10). Per-action policy gating like Saathi's `evaluate_action` (S-08) is **not possible**. Safety must come from domain allowlists, custom handoff tools, network-layer holds (U-02) and running inside a VM/container.
- Defaults are cloud-oriented (B-04), telemetry is on (B-12) and the judge costs an extra LLM request (B-11). Every one must be set explicitly.

## 4. Scope

**In scope**
- An engine abstraction in the orchestrator, with the current loop moved unchanged into `LegacyEngine`
- `BrowserUseEngine` behind a flag (`SAATHI_ENGINE=legacy|browser_use`, default `legacy`)
- Handoff tool, completion referee, verifiers, stuck detection, safety wrapper
- A spike (probes P-1…P-7) that settles every UNVERIFIED assumption before the engine is built on it

**Out of scope (do not do unless a task says so)**
- Changing the UI, REST routes or `TaskState` fields (additive optional fields only, with a test)
- Removing the vault code (separate cleanup task, later)
- Changing the legacy engine's behavior
- Real government portals or real personal data. Use `/sim-portal` and fake data only.

## 5. Environment facts (fill in during T0.1)

| Item | Value |
|---|---|
| OS / Python / Node | Fedora Linux 45 (KDE Plasma Desktop Edition, kernel `7.3.4-300.fc45.x86_64`), Python `3.15.2` (`venv`), Node `v22.23.1` / npm `10.9.8` |
| Test command and baseline | `python -m unittest discover -s tests -v` (8 pass / 0 fail) + `node --test frontend/tests/task-stream.test.js` (2 pass / 0 fail). (`pytest` not installed in `venv`.) |
| LLM for the spike | Read `SPIKE_LLM_BASE_URL`, `SPIKE_LLM_MODEL`, `SPIKE_LLM_API_KEY` from env (`OQ-1`). Target is `qwen3:14b` via LAN Ollama in lab (currently unreachable from laptop; laptop lacks compute for local models, no hosted key configured yet). |
| Where autonomous runs execute | Local rootless container on laptop (`podman` preferred, `docker` fallback; `OQ-2`): repo read-only, only `spike/` and `docs/browser-use/` writable; no host profile, home mount, credentials, or SSH keys. |
| Chromium available to Playwright | Yes — `/home/muzammilck/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome` |

## 6. Glossary

- **Engine** — the component that runs a task loop and updates `TaskState`.
- **Referee** — Saathi code that decides if a task is truly complete, independent of the agent.
- **Verifier** — a deterministic check for a specific kind of task (receipt on page, URL/text, media playing).
- **Handoff** — a pause that needs the human (OTP, CAPTCHA, approval, final submit, missing info).
- **Probe** — a small script (`spike/…`) that tests one UNVERIFIED assumption and records the result.
- **Evidence ID** — `S-xx` (Saathi), `B-xx` (browser-use), `U-xx` (unverified), in `EVIDENCE.md`.
