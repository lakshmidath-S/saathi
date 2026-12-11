# TRACKER — Saathi × browser-use integration

**Created:** 2026-12-09
**Evidence pinned to:** Saathi commit `6b8f80fcbe639631808893c00f9d0088b996fe65`, browser-use `1.0.12`
**Last updated:** 2026-12-11 (agent: T5.1 DONE — all non-lab tasks DONE; T1.3b and T4.1 AWAITING-LAB)
**Current task:** None remaining offline (`T1.3b` and `T4.1` `AWAITING-LAB`; run sheet at `docs/browser-use/LAB_RUN.md`)
**Baseline (from T0.1):** tests 10 pass (8 Python + 2 Node) / 0 fail; `verify_evidence.py` 0 FAILED (32 ok)

---

## Status legend

| Status | Meaning |
|---|---|
| `TODO` | Not started |
| `IN-PROGRESS` | Being worked on. **Only one task at a time.** |
| `AWAITING-HUMAN` | Finished, but a human decision or check is required before continuing |
| `AWAITING-LAB` | Waiting for lab LAN Ollama worker access; do not skip, fake, or simulate |
| `BLOCKED` | Cannot proceed; reason under "Blockers" |
| `DONE` | All "Done when" met, verification run, evidence recorded |
| `PARKED` | Postponed on purpose. Never start it; only the human can un-park |

## Rules for updating (agent)

1. Before starting: set the task `IN-PROGRESS`, update "Current task" and "Last updated".
2. Pick the first `TODO` task in table order whose dependencies are all `DONE`. Never start a task in Phase 2 or later before `T1.G` is `DONE`.
3. Run `verify_evidence.py` at session start and before `DONE`. Record the result line in the Evidence column. Any FAIL → stop and report.
4. Evidence column: one line per verification command (command + result) plus the commit hash. Cite the evidence IDs relied on (e.g. `S-04, B-06`).
5. Add a session-log line (newest first). Update probe results in the table below and in `EVIDENCE.md` §D.
6. Human-gate tasks end as `AWAITING-HUMAN`; do not continue until the human changes the status.
7. Never put secrets or personal data here (I-6, I-8).

---

## Tasks

### Phase 0 — Baseline

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T0.1 | Re-verify evidence and measure baseline **[human gate]** | — | DONE | `verify_evidence.py` -> 32 ok, 0 FAILED; `python -m unittest discover -s tests -v` -> 8 pass/0 fail; `node --test frontend/tests/task-stream.test.js` -> 2 pass/0 fail; HEAD `6b8f80f`; branch `feat/browser-use` confirmed by human; closes U-09 (relies on S-*, B-*) |

### Phase 1 — Spike

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T1.1 | Probe harness, recording proxy, P-0, and U-04 offline | T0.1, OQ-1, OQ-2 | DONE | `podman` `unittest spike.test_proxy_unit` -> 6/6 ok; `python -m spike.p0_scripted_cdp` -> exit 0 (`completed`, 2 steps); `python -m spike.p4_scripted_payload` -> exit 0 (`completed`, `judgement_success=True`, `raw_secret_hits=[]` on UserPrompt/ToolReturn, JPEG `BinaryContent` 33469 B verified, real HTTP checked at lab); `t1_1_proxy_probe --mock` -> 2 steps, 3 logged requests (`canary_task_token` redacted); `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-09, B-11, B-12, B-15..B-18; closes `U-04` offline (`SPIKE_REPORT.md`, `spike/p4_output.json`) |
| T1.2 | P-1 attach and P-2 request hold | T1.1 | DONE | `podman` `python -m spike.p1_attach` -> exit 0 (`acted_on_existing_target=True`, `7/7` concurrent Playwright screenshots ok); `python -m spike.p2_route_hold` -> exit 0 (`continue`: held `0.801s` w/ `0` server hits then `1` receipt; `abort`: `0` server hits); `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-07b, B-08b, B-16, B-17; closes `U-01` & `U-02` (plumbing; `SPIKE_REPORT.md`, `spike/p1_output.json`, `spike/p2_output.json`) |
| T1.3a | P-6 YouTube verifier (Playwright only, no model) | T1.1 | DONE | `podman run ... python -m spike.p6_youtube_verifier` -> exit 0, 8/8 local fixtures + live YouTube verified (`delta_s=3.006s` after play click, `3.011s` with `--autoplay-policy=no-user-gesture-required`; `spike/p6_output.json`); `verify_evidence.py` -> 32 ok, 0 FAILED; closes `U-06` (`docs/browser-use/SPIKE_REPORT.md`) |
| T1.3b | P-3 model comparison (`qwen3:14b` + hosted) | T1.2, OQ-3, lab | AWAITING-LAB | Needs lab LAN Ollama worker |
| T1.4 | P-5 handoff timing and P-7 sequential runs | T1.2 | DONE | `podman` `python -m spike.p7_sequential` -> exit 0 (`same_target=True`, `same_url_preserved=True`, `same_session_storage_preserved=True`, `income_val='120000'`); `python -m spike.p5_handoff` -> exit 0 (`timeout=60` cancelled tool at `61.2s` w/ `status='timeout'`; `timeout=600` resumed `120s` handoff at `120.2s` w/ `status='completed'`); `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-06, B-07a, B-13, B-16, B-19; closes `U-05` & `U-07` (plumbing; `SPIKE_REPORT.md`, `spike/p5_output.json`, `spike/p7_output.json`) |
| T1.G | Spike gate **[automatic gate per D-017]** | T1.1, T1.2, T1.3a, T1.4 | DONE | Automatic gate (`D-017`) PASSED: `U-01`, `U-02`, `U-05`, `U-07` all `VERIFIED` (plumbing); `U-04` `VERIFIED` (offline); `U-06`, `U-09` `VERIFIED`; `U-03` remains `pending: lab` (`T1.3b` `AWAITING-LAB`); conditional decisions `D-003, D-005, D-006, D-011` hold at plumbing layer; `verify_evidence.py` -> 35 ok, 0 FAILED (`Phase reports` updated) |

### Phase 2 — Engine abstraction

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T2.1 | State contract test, then extract `LegacyEngine` | T1.G | DONE | `python -m unittest discover -s tests -v` -> 13 ok (incl. 5 contract tests in `tests/test_state_contract.py`); `node --test frontend/tests/task-stream.test.js` -> 2 pass/0 fail; `verify_evidence.py` -> 35 ok, 0 FAILED (updated `S-01/S-02/S-10` paths to `engines/legacy.py` and `S-16` subset check per `BUILD.md`); `SAATHI_ENGINE` defaults to `'legacy'`; relies on S-01, S-11..S-14 |
| T2.2 | `BrowserUseEngine` skeleton | T2.1 | DONE | `python -m unittest discover -s tests -v` -> 18 ok (5 new fake-agent tests in `tests/test_browser_use_engine.py`: COMPLETED w/ step logs, FAILED on exception/timeout, STOPPED on Master Stop, explicit factory); `node --test frontend/tests/task-stream.test.js` -> 2 pass/0 fail; `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-01, B-02, B-04, B-05, B-06, B-09, B-12 |
| T2.3 | Read-only observer | T2.2, U-01 | DONE | Host `python -m unittest discover -s tests -v` -> 20 ok / 1 browser-skipped (`tests/test_observer.py` strict read-only fake page); `podman` `SAATHI_RUN_BROWSER_TESTS=1 python -m unittest tests.test_observer -v` -> 3/3 ok (CDP-attached `/sim-portal` live observer); `node --test frontend/tests/task-stream.test.js` -> 2/2 ok; `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-08b, S-11c, D-003, D-004 |

### Phase 3 — Handoffs and completion

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T3.1 | `request_handoff` tool | T2.2, U-05 | DONE | `python -m unittest discover -s tests -v` -> 24 ok / 1 browser-skipped (4 new tests in `tests/test_handoff_tool.py`: registration + `extend_system_message`, RUNNING->AWAITING_HANDOFF->RUNNING->COMPLETED, decline handling, Master Stop during handoff -> STOPPED); `node --test frontend/tests/task-stream.test.js` -> 2/2 ok; `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-07a, B-07b, S-11b, S-14, D-006 |
| T3.2 | `CompletionReferee` and `completion` field | T2.2 | DONE | `python -m unittest discover -s tests -v` -> 26 ok / 1 browser-skipped (`tests/test_completion_referee.py` D-008 table + disagreements, `tests/test_state_contract.py` additive `completion`); `node --test frontend/tests/task-stream.test.js` -> 3/3 ok (`U-08`); `verify_evidence.py` -> 35 ok, 0 FAILED; closes `U-08`; relies on S-02, S-11a, B-03, B-11, D-007..D-009, D-018 |
| T3.3 | Verifiers and stuck detection | T3.2, U-06 | DONE | `podman` `SAATHI_RUN_BROWSER_TESTS=1 python -m unittest tests.test_verifiers -v` -> 7/7 ok (media `<video>` playing/paused + receipt fixture); host `python -m unittest discover -s tests -v` -> 32 ok / 2 browser-skipped; `node --test frontend/tests/task-stream.test.js` -> 3/3 ok; `verify_evidence.py` -> 35 ok, 0 FAILED; relies on S-04, S-09, D-007, U-06 |
| T3.4 | Safety wrapper | T2.2, U-02 | DONE | `podman` `SAATHI_RUN_BROWSER_TESTS=1 unittest tests.{test_observer,test_verifiers,test_safety_wrapper}` -> 14/14 ok (incl. end-to-end `/sim-portal/step3` held POST -> `FINAL_SUBMIT` handoff -> approval -> `SAATHI-INC-2026-84721`); host `python -m unittest discover -s tests -v` -> 35 ok / 3 browser-skipped (proves unsandboxed refusal without `SAATHI_SANDBOXED=1`, domain derivation, GET/POST continue/abort); `node --test` -> 3/3 ok; `verify_evidence.py` -> 35 ok, 0 FAILED; relies on B-04, B-08b, B-10, B-12, B-15, D-010..D-012 |

### Phase 4 — Integration check

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T4.1 | End-to-end demo runs **[human gate]** | T2.3, T3.1–T3.4, lab | AWAITING-LAB | Needs lab LAN Ollama worker |

### Phase 5 — Lab handoff

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T5.1 | Lab run sheet (`docs/browser-use/LAB_RUN.md`) | T3.4 | DONE | Exact commands and env vars for `T1.3b` and `T4.1` written to `docs/browser-use/LAB_RUN.md` (no caveat lists); `verify_evidence.py` -> 35 ok, 0 FAILED; relies on D-016, OQ-1..OQ-3 |

### Parked

| ID | Title | Status |
|---|---|---|
| DF-1 | UI display of verification state | PARKED |
| DF-2 | Quick fixes to the legacy engine (expose navigate/wait/go_back; settle checks) | PARKED |
| DF-3 | Vault removal and cleanup | PARKED |
| DF-4 | Benchmark suite across models and tasks | PARKED |

---

## Unverified assumptions: probe results (mirror of EVIDENCE.md §D)

| ID | Assumption | Probe | Result (VERIFIED / REFUTED / pending) | Date | Where the proof is |
|---|---|---|---|---|---|
| U-01 | browser-use attaches via `cdp_url` to a Saathi-launched Chromium | P-1 | VERIFIED (plumbing) | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p1_output.json` |
| U-02 | Playwright route can hold non-GET requests while browser-use drives | P-2 | VERIFIED (plumbing) | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p2_output.json` |
| U-03 | `qwen3:14b` via Ollama `/v1` completes tasks acceptably | P-3 | pending: lab | | |
| U-04 | What the judge/agent send to the LLM | P-4 | VERIFIED (offline; HTTP at lab) | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p4_output.json` |
| U-05 | Long handoff wait inside a custom tool is safe; timeout behavior | P-5 | VERIFIED (plumbing; tool choice at lab) | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p5_output.json` |
| U-06 | Reliable "media playing" check on YouTube | P-6 | VERIFIED | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p6_output.json` |
| U-07 | Sequential Agents on one `Browser(keep_alive=True)` | P-7 | VERIFIED (plumbing) | 2026-12-11 | `docs/browser-use/SPIKE_REPORT.md`, `spike/p7_output.json` |
| U-08 | Optional `completion` field does not break the UI | T3.2 | VERIFIED | 2026-12-11 | `tests/test_state_contract.py`, `frontend/tests/task-stream.test.js` |
| U-09 | Existing tests pass on the developer machine | T0.1 | VERIFIED | 2026-12-11 | `docs/browser-use/BASELINE.md` |

## Open questions status (DECISIONS.md §E)

| ID | Status | Answer |
|---|---|---|
| OQ-1 | answered | Read `SPIKE_LLM_BASE_URL`, `SPIKE_LLM_MODEL`, `SPIKE_LLM_API_KEY` from env (no hard-coded IP; lab unreachable right now; laptop lacks model compute; hosted model acceptable for `/sim-portal` fake-data probes; currently `(C) none yet`) |
| OQ-2 | answered | Local rootless container (`podman` preferred, `docker` fallback): repo RO, `spike/` and `docs/browser-use/` RW; no host profile/home/creds/SSH; env-only keys |
| OQ-3 | open (proposal in DECISIONS.md) | |
| OQ-4 | answered | Branch `feat/browser-use`; user reviews and merges everything himself |
| OQ-5 | open | |
| OQ-6 | answered | Allowed during dev/testing (fake data `/sim-portal` only for spike) |

## Blockers and questions for the human

| # | Date | Task | Question / blocker | Human answer |
|---|---|---|---|---|
| 1 | 2026-12-11 | T0.1 → T1.1 | `OQ-1`, `OQ-2`, `OQ-4` answered. Plan split `T1.3` → `T1.3a` + `T1.3b` (`AWAITING-LAB`), `T4.1` `AWAITING-LAB`. Note: live model probes still wait on a `SPIKE_LLM_*` model/key (currently `(C) none yet`). | _resolved for T1.1 plumbing_ |

## Session log (newest first)

| Date | Task | What was done | Commit | `verify_evidence.py` | Result |
|---|---|---|---|---|---|
| 2026-12-11 | Offline integration audit | S-19, S-20 in `EVIDENCE.md` record a scripted UI receipt and reproduced defects. Python suite with browser tests 38/38, frontend 3/3, production UI build passed. T1.3b and T4.1 await lab access. | Tested `c1f94e5` | 35 passed | Findings open |
| 2026-12-11 | T5.1 | Wrote `docs/browser-use/LAB_RUN.md` containing only the exact env vars and commands for lab `T1.3b` and `T4.1` | pending | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T3.4 | Built safety wrapper (`engines/safety.py`: `SAATHI_SANDBOXED=1` guard, `derive_allowed_domains`, `install_non_get_hold` wired to `FINAL_SUBMIT`), `build_sandboxed_cdp_bundle` in `factory.py`, and `tests/test_safety_wrapper.py` (verified in `podman` against `/sim-portal/step3` POST hold + host unit tests) | `2daad32` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T3.3 | Implemented `verifiers/{receipt,page,media}.py`, verifier registry, and `StuckDetector` (`engines/stuck.py`), wired L3+L4 into `BrowserUseEngine` & `ReadOnlyObserver`, fixed final observer sampling before `stop()`, verified w/ 6 unit + `podman` real-Chromium fixture tests | `594643b` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T3.2 | Implemented pure `evaluate_completion` (`engines/completion.py`), reused `receipt_confirmation_message` in `engine._finish_on_receipt`, added optional `TaskState.completion` (`saathi/models.py`), wired `BrowserUseEngine`, and added D-008 table + `U-08` contract tests | `2450d16` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T3.1 | Built `request_handoff(kind, message)` (`engines/handoffs.py`), `HANDOFF_SYSTEM_INSTRUCTIONS` in `factory.py`, wired `STOPPED` guard in `BrowserUseEngine`, and added 4 unit tests in `tests/test_handoff_tool.py` | `c6e0942` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T2.3 | Built `ReadOnlyObserver` (`engines/observer.py`), wired into `BrowserUseEngine` & `AgentBuildSpec.page`, verified w/ fake-page unit tests (2/2) + `podman` browser test against CDP `/sim-portal` (3/3) | `d6b7fd5` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T2.2 | Implemented `BrowserUseEngine` (`engines/browser_use_engine.py`), explicit `factory.py`, `SAATHI_ENGINE=browser_use` selection (`legacy` default unchanged), and 5 fake-agent unit tests (`tests/test_browser_use_engine.py`); 18 Python + 2 Node tests pass | `ca68b2b` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T2.1 | Added golden contract test `tests/test_state_contract.py` first, defined `TaskEngine` protocol (`engines/base.py`), extracted `_run_loop` verbatim into `LegacyEngine` (`engines/legacy.py`) with `SAATHI_ENGINE` default `'legacy'`, updated `verify_evidence.py` (`S-01,S-02,S-10,S-16`) & `EVIDENCE.md`; all 13 Python + 2 Node tests pass | `06b6d92` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.G | Verified automatic spike gate (`D-017`): `U-01, U-02, U-05, U-07` all `VERIFIED` (plumbing), `U-04` offline `VERIFIED`, `U-06`/`U-09` `VERIFIED`, `U-03` `pending: lab`; conditional decisions `D-003, D-005, D-006, D-011` hold; wrote Phase 1 gate report | `e36ea74` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.4 | Ran `P-7` (`spike/p7_sequential.py`) & `P-5` (`spike/p5_handoff.py`) in `podman` (`SPIKE_MODEL=scripted`): verified sequential `Browser(keep_alive=True)` state reuse and `120s` handoff vs `timeout=60`/`600`; settled `U-05` & `U-07` | `3531011` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.2 | Ran `P-1` (`spike/p1_attach.py`) and `P-2` (`spike/p2_route_hold.py`) inside `podman` (`SPIKE_MODEL=scripted`): verified single-target attach + `7/7` observer screenshots + `Guard` & `context.route` POST hold/continue/abort; settled `U-01` & `U-02` | `3462e49` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.1 | Completed `T1.1` (offline-first): verified `P-0` CDP attach, `SPIKE_MODEL=scripted` harness, mock recording proxy, and `P-4` offline payload inspection (`spike/p4_scripted_payload.py` -> `U-04` VERIFIED offline for messages/images/secrets; real HTTP payload at lab) | `84b0694` | 35 ok, 0 FAILED | DONE |
| 2026-12-11 | Step 0 | Updated `DECISIONS.md` (`D-016`, `D-017`, `D-018` Accepted), `BUILD.md` (`T1.G` automatic gate, added `T5.1`), `TRACKER.md` (`T1.G` auto, `T5.1` TODO, `T1.3b`/`T4.1` `AWAITING-LAB`) | `2a11666` | 34 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.1 | Extended `T1.1` per approved plan change (`BUILD.md`, `DECISIONS.md` §F `D-016`): verified `FunctionModel` (`B-16`) & REPL helpers (`B-17`), ran `P-0` (`spike/p0_scripted_cdp.py`, exit 0, 2 steps) & `SPIKE_MODEL=scripted` in `spike/common.py` (`6/6` unit tests + mock proxy probe in `podman`); real-model questions stay `AWAITING-LAB` | `6b8f80f` | 34 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.3a | Ran `P-6` Playwright YouTube/media verifier inside rootless `podman` (`8/8` local fixtures + live YouTube with default & `--autoplay-policy=no-user-gesture-required`); settled `U-06` as `VERIFIED` | `6b8f80f` | 32 ok, 0 FAILED | DONE |
| 2026-12-11 | T1.1 | Built `spike/` harness, recording proxy & rootless `podman` image (`saathi-spike:latest`); ran 5 unit tests + mock-upstream `Agent` probe in container (3 logged requests, 0 leaked canaries); `U-04` marked `pending: no model available` | `6b8f80f` | 32 ok, 0 FAILED | DONE |
| 2026-12-11 | Plan | Applied approved plan change (`BUILD.md`, `TRACKER.md`, `CONTEXT.md`, `EVIDENCE.md`): split `T1.3` into `T1.3a`/`T1.3b`, added `AWAITING-LAB` (`T1.3b`, `T4.1`), updated `T1.G`, recorded `OQ-1`/`OQ-2`/`OQ-4` | `6b8f80f` | 32 ok, 0 FAILED | DONE |
| 2026-12-11 | T0.1 | Recorded human confirmation of `feat/browser-use` (`OQ-4`) and `qwen3:14b` LAN Machine 1 (`OQ-1`); closed `T0.1` as `DONE`; `T1.1` waiting on `OQ-2` | `6b8f80f` | 32 ok, 0 FAILED | DONE |
| 2026-12-11 | T0.1 | Recorded env facts, `6fb2df1..6b8f80f` diff, verified `browser-use==1.0.12` & Chromium, ran Python/Node baseline tests (10 pass/0 fail), filled `CONTEXT.md` §5, wrote `BASELINE.md`, closed `U-09` | `6b8f80f` | 32 ok, 0 FAILED | AWAITING-HUMAN |

## Phase reports

### Phase 1 — Spike Gate Report (`T1.G`, 2026-12-11, automatic per `D-017`)

- **What exists:** Rootless `podman` sandbox (`spike/Containerfile`), OpenAI recording proxy + mock probe (`spike/recording_proxy.py`, `spike/t1_1_proxy_probe.py`), `SPIKE_MODEL=scripted` `FunctionModel` harness (`spike/common.py`), and executed probes `P-0` (`spike/p0_scripted_cdp.py`), `P-1` (`spike/p1_attach.py`), `P-2` (`spike/p2_route_hold.py`), `P-4` offline (`spike/p4_scripted_payload.py`), `P-5` (`spike/p5_handoff.py`), `P-6` (`spike/p6_youtube_verifier.py`), and `P-7` (`spike/p7_sequential.py`).
- **What is `VERIFIED`:**
  - `U-01` (`D-003`, `D-004`): `Browser(cdp_url=..., allowed_domains=['127.0.0.1'], keep_alive=True)` attaches to Playwright's navigated `/sim-portal` target cleanly (`7/7` concurrent Playwright screenshots ok).
  - `U-02` (`D-011`): Playwright `context.route("**/*", ...)` coexists with `allowed_domains` `Guard` (`Fetch.enable`), holds non-GET POST with `0` server hits, and cleanly executes both `route.continue_()` and `route.abort()`.
  - `U-04` (offline): Inspected `FunctionModel` turns + `judge_cached` — `UserPromptPart` & `ToolReturnPart` redact `sensitive_data` into `<secret:name>` (`browser_use.repl.redact`), while `show_image(screenshot())` and final judge attach JPEG `BinaryContent`.
  - `U-05` (`D-006`): `@tools.action` `request_handoff(kind, message)` awaits `asyncio.Event` cleanly; wait time counts against `Agent.run(timeout=...)` (`60 s` cancels at `61.2 s`, `600 s` resumes cleanly after `120 s` wait).
  - `U-06`: Playwright DOM + `3 s` `currentTime` advance check verifies local HTML5 and live YouTube playback (notes `--autoplay-policy=no-user-gesture-required` vs play click).
  - `U-07` (`D-005`): Sequential `Agent` runs reuse one `Browser(cdp_url=..., keep_alive=True)` preserving target ID, URL, DOM, and `sessionStorage`.
  - `U-09`: Host baseline tests (`8/8` Python + `2/2` Node) & `verify_evidence.py` (`35 ok, 0 FAILED`).
- **Still unverified / `AWAITING-LAB`:** `U-03` (`qwen3:14b` via Ollama `/v1`), real HTTP wire payloads via `recording_proxy.py` (`U-04` lab check), whether a real LLM invokes `request_handoff`, and `U-08` (checked in `T3.2`).
- **Risks:** `run(timeout=...)` bounds total wait including human handoffs (`P-5`); unmuted direct YouTube playback pauses without gesture or autoplay flag (`P-6`); `sensitive_data` does not redact secrets rendered inside JPEG screenshots (`P-4`).
- **Gate verdict:** `U-01`, `U-02`, `U-05`, `U-07` are all `VERIFIED` -> **PASS** (`D-017`), proceeding to `T2.1`.
