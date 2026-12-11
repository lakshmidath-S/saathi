# DECISIONS — Saathi × browser-use integration

**How to use (agent):** Accepted decisions are settled. If a task seems to need breaking one, or an invariant, **stop** and record it under "Blockers" in `TRACKER.md`. Propose new decisions in section F; they become Accepted only when the human says so. Every decision cites evidence IDs (`EVIDENCE.md`); if a cited fact is `UNVERIFIED`, the decision is **conditional** on its probe.

---

## A. Invariants (hold for every task)

| ID | Invariant |
|---|---|
| I-1 | **No guessing.** Use only library symbols and repo behavior listed in `EVIDENCE.md` or verified by running code in this session. Unknown → mark UNVERIFIED and write a probe. |
| I-2 | Run `verify_evidence.py` at session start and before marking a task DONE. Any FAIL → stop and report. |
| I-3 | One task per run. Stay inside the task's file scope; justify any extra file in `git diff --stat`. |
| I-4 | The legacy engine's behavior does not change unless a task says so. Default engine stays `legacy` until the human flips it. |
| I-5 | UI contract is frozen (S-11, S-12): no removed/renamed `TaskState` fields, no new `TaskStatus` values, no changed routes. Additive optional fields only, with a contract test. |
| I-6 | Fake data and `/sim-portal` only. Never run against real portals or real personal data. |
| I-7 | Autonomous browser-use runs happen only in a VM/container and never on a logged-in browser profile (B-10). |
| I-8 | No secrets (API keys, tokens) in code, logs, tracker or commits. |
| I-9 | Unit tests use fakes (fake agent, fake LLM, fake page). Tests needing a real browser are marked `@pytest.mark.browser` and skip when Chromium is absent. No real network in unit tests. |
| I-10 | New facts discovered during work go into `EVIDENCE.md` (and `verify_evidence.py` when testable offline) in the same commit that relies on them. |

---

## B. Accepted decisions

| ID | Decision | Evidence | Condition |
|---|---|---|---|
| D-001 | Add an **engine abstraction** behind the unchanged orchestrator contract. Move the current loop into `LegacyEngine` with zero behavior change; add `BrowserUseEngine`; select with env `SAATHI_ENGINE` (`legacy` default). | S-11c, S-12, S-13, S-14 | — |
| D-002 | **Saathi is the shell and referee; browser-use is the hands.** Saathi owns task state, handoffs, completion verdicts and the UI contract. | S-02, B-03, B-11 | — |
| D-003 | **Browser:** Saathi launches Chromium (Playwright, with a debug port, fresh temp profile) and browser-use attaches with `Browser(cdp_url=..., allowed_domains=[...], keep_alive=True)`. Never `Browser('chromium', cdp_url=...)`. | B-08a, B-08b, S-10 | **Conditional on U-01.** Fallback if refuted: let browser-use own a local browser and have Saathi observe through its own CDP connection (decide after P-1). |
| D-004 | **Live progress** = a `logging.Handler` on `'browser_use'` plus a read-only observer that refreshes screenshot/URL/title. No hooks are available. | B-05, S-11c | Observer depends on U-01. |
| D-005 | **Stop** = cancel the asyncio task around `agent.run()`. **Resume after a handoff** = new `Agent` on the same browser (`keep_alive=True`) with a task that states the current situation. | B-06, B-13 | Resume depends on U-07. |
| D-006 | **Handoffs** are a custom tool `request_handoff(kind, message)` that awaits Saathi's existing `_wait_for_handoff` and returns the human's answer. The system prompt (`extend_system_message`) tells the agent to call it for OTP, CAPTCHA, payment, final submit, and missing information. | B-07a, B-07b, S-14, S-11b | **Conditional on U-05.** |
| D-007 | **Completion is decided by Saathi using layers:** L1 agent says done (`is_done()` and `is_successful()`); L2 judge verdict (`judgement()`); L3 a task-specific **verifier** run by Saathi; L4 stuck detection and timeouts. Verdict table in D-008. | S-02, S-04, B-03, B-11 | Judge use depends on U-04. |
| D-008 | **Verdict table:** `COMPLETED` only if L1 success AND (L3 passes, or no verifier exists → completed but flagged unverified in the message and `completion` field). `FAILED` if L3 fails, or L1 reports failure, or timeout/stuck. A disagreement between L1/L2 and L3 is resolved in favor of **L3**. | S-02, S-11a | — |
| D-009 | **UI contract:** no new `TaskStatus`. "Unverified" is shown by an optional additive field `completion` (`agent_done, judge, verifier, verdict, reason`) plus a chat message. | S-11a, S-11c, I-5 | **Conditional on U-08.** |
| D-010 | **Safety wrapper:** explicit LLM, explicit `Browser(...)`, `allowed_domains` derived per task (start URL host plus user-approved hosts), `ANONYMIZED_TELEMETRY=false` set before import, pinned `browser-use==1.0.12`. | B-04, B-08b, B-12, B-00 | — |
| D-011 | **Submit control:** because per-action gating is impossible (B-02, B-05), hold non-GET requests at the network layer (Playwright route) and ask for approval via the existing `FINAL_SUBMIT` handoff. Prompt rules alone are not enforcement. | S-08, B-10 | **Conditional on U-02.** If refuted: fall back to VM isolation plus prompt rules and tell the human. |
| D-012 | **Data to the model:** use `sensitive_data` placeholders for any personal value a task needs, and pass only the keys needed. They protect text only, not screenshots or page JS. | B-15, B-10 | Re-check what is sent with P-4. |
| D-013 | The vault is dropped, but its coupling (S-15) stays untouched until a later cleanup task, so the legacy engine keeps working. | S-15 | — |
| D-014 | `judge` is **ON during the spike** to measure it. The final default is decided after P-4 (cost, content sent). | B-11 | U-04 |
| D-015 | Local models are reached via `ChatOpenAI(base_url=<ollama>/v1)`; a hosted model is the quality baseline in P-3. | B-09 | U-03 |
| D-016 | **Offline-first build:** all work that does not need the lab is built and verified now, using fakes, a scripted Pydantic AI `FunctionModel` (only after the `P-0` feasibility probe passes) and Playwright against `/sim-portal` inside the container. Real-model behavior is verified later at the lab. | B-16, B-17, `spike/p0_scripted_cdp.py` | Real-model behavior stays `AWAITING-LAB` (`T1.3b`, `T4.1`). |
| D-017 | **`T1.G` is an automatic gate:** continue only if `U-01`, `U-02`, `U-05` and `U-07` are all `VERIFIED`. If any is `REFUTED` or still `pending`, STOP and report which of `D-003`, `D-005`, `D-006`, `D-011` it affects. | D-003, D-005, D-006, D-011 | `U-04` settled offline for scripted payloads; real HTTP payload & `U-03` checked at lab. |
| D-018 | **Default engine & UI contract:** the default engine stays `'legacy'`. Never change the default. The UI contract changes only by additive optional fields, with a contract test. | I-4, I-5, S-11, S-12 | — |

## C. Rejected alternatives

| Alternative | Why rejected |
|---|---|
| Replace Saathi's orchestrator wholesale with browser-use | Loses the UI contract, handoff flow and Master Stop that already work (S-11…S-14). |
| Trust `is_successful()` alone | It is the agent grading itself (B-03). |
| Per-action policy checks like `evaluate_action` | Not possible with the 1.0 model-writes-Python design (B-02, B-05, B-10). |
| Add a new `TaskStatus` for "unverified" | Breaks the frozen UI contract (S-11a, I-5). |
| Rely on prompt rules for submit control | Not enforcement (B-10). |
| Upgrade browser-use freely | The API moved a lot in 1.0 (B-02…B-06); upgrades go through a task that re-runs `verify_evidence.py`. |

## D. Deferred

| ID | Item |
|---|---|
| DF-1 | UI changes to display verification state |
| DF-2 | Quick fixes to the legacy engine (expose `navigate`/`wait`/`go_back`; post-action settle checks) |
| DF-3 | Vault removal and `fill_field`/policy cleanup |
| DF-4 | Benchmark suite across models and tasks |

## E. Open questions (human answers; agent must not guess)

| ID | Question | Needed by |
|---|---|---|
| OQ-1 | Which LLM for the spike and demos: local `qwen3:14b` via the LAN Ollama worker, a hosted model (which, and whose key), or both? | T1.1 |
| OQ-2 | Where do autonomous runs execute (VM or container, and which)? | T1.1 |
| OQ-3 | Which demo tasks define "done"? Proposed: (a) `/sim-portal` form fill with fake data, (b) search and play a song on YouTube, (c) read-only data extraction. | T1.3 |
| OQ-4 | Branch name for the work (proposed `feat/browser-use-engine`) and who reviews merges (the friend owns the repo). | T0.1 |
| OQ-5 | Keep `judge` on in production runs (extra cost, possible screenshot sent), or off? | after P-4 |
| OQ-6 | Is a hosted model acceptable given personal data in prompts, or must everything stay on the LAN? | T1.1 |

## F. Proposed decisions (agent adds; human accepts or rejects)

| ID | Proposed by task | Proposal | Evidence | Human decision |
|---|---|---|---|---|
| — | — | — | — | — |
