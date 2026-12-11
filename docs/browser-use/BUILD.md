# BUILD — Saathi × browser-use integration

**Agent: read this before every task.** One task per run, in tracker order. Cite the evidence IDs you rely on in code comments and in the tracker evidence column.

**Order of work:** prove the assumptions first (Phase 1 spike), then build (Phases 2–4). Do not start Phase 2 until the spike gate (`T1.G`) is `DONE`.

## Definition of Done (every task)

1. All "Done when" items met.
2. Every "Verify" command run for real and passed; one-line result per command in `TRACKER.md`.
3. `python docs/browser-use/verify_evidence.py --saathi-root .` → 0 FAILED.
4. Existing tests still match the baseline recorded in `T0.1`; new tests pass.
5. Invariants I-1…I-10 checked on the diff (`DECISIONS.md` §A).
6. `git diff --stat` only touches files listed for the task (plus tests, docs, tracker).
7. `TRACKER.md` updated; commit message `T<id>: <title>`.

If a criterion fails, the task stays `IN-PROGRESS`; if you cannot proceed, mark `BLOCKED` with the reason. Tasks marked **[human gate]** end as `AWAITING-HUMAN`.

---

## Phase 0 — Baseline

### T0.1 — Re-verify evidence and measure the baseline  **[human gate]**
- **Depends on:** —
- **Evidence:** all (S-*, B-*); closes U-09.
- **Goal:** Confirm the ledger matches the developer's machine, and record the real test baseline.
- **Files:** `CONTEXT.md` §5, `TRACKER.md`, `docs/browser-use/BASELINE.md` (new).
- **Build:** (1) record OS, Python, Node, `git log -1`; confirm the commit matches `EVIDENCE.md` or list what changed (`git diff 6fb2df1..HEAD --stat`); (2) install `browser-use==1.0.12` into the project venv from a new `requirements-browser-use.txt` (do not edit `requirements.txt`); (3) run `verify_evidence.py`; (4) install Playwright Chromium and run the existing tests; record pass/fail counts; (5) create the work branch (OQ-4).
- **Done when:** `BASELINE.md` lists the environment and test results; `verify_evidence.py` result is recorded (FAIL rows listed); the human confirms the branch name.
- **Verify:** `python docs/browser-use/verify_evidence.py --saathi-root .`; the repo's test command.
- **Don't:** change source files; fix failing tests; run anything against the internet portals.

---

## Phase 1 — Spike (settle the unverified assumptions; no Saathi source changes)

All probe code lives in `spike/` and is throwaway. Config comes from env vars (`SPIKE_LLM_BASE_URL`, `SPIKE_LLM_MODEL`, `SPIKE_LLM_API_KEY`, or `SPIKE_MODEL=scripted` for no-LLM plumbing probes); never hard-code keys (I-8). Run inside the VM/container (I-7) with `ANONYMIZED_TELEMETRY=false`.

**Plan change (Accepted D-016, D-017, D-018):** All work not needing the lab (`T1.1` through `T3.4`, plus `T5.1`) is built and verified offline now using fakes, `SPIKE_MODEL=scripted` (`FunctionModel`, `judge=False`, `B-16`, `B-17`), and Playwright against `/sim-portal` in the container. Scripted runs prove **plumbing only**; real-model behavior (`U-03`, HTTP proxy real-LLM payloads, and real-model tool choices) stays `AWAITING-LAB` (`T1.3b`, `T4.1`).

### T1.1 — Probe harness, recording proxy, `P-0`, and offline `U-04` payload inspection  (P-4 tooling, P-0, P-4 offline)
- **Depends on:** T0.1 (approved), OQ-1, OQ-2 answered
- **Evidence:** B-09, B-11, B-12, B-15, B-16, B-17; U-04.
- **Goal:** See what browser-use sends over HTTP (mock/real) and inspect in-process exactly what the scripted `FunctionModel` receives (`messages`, instructions, images via `show_image`, and `<secret:name>` handling via `sensitive_data`).
- **Files:** `spike/recording_proxy.py`, `spike/common.py`, `spike/p0_scripted_cdp.py`, `spike/p4_scripted_payload.py`, `spike/t1_1_proxy_probe.py`, `spike/test_proxy_unit.py`, `spike/README.md`.
- **Build:** (1) `P-0` feasibility probe (`Agent(task='x', llm=FunctionModel(fn), browser=Browser(cdp_url=...), judge=False)`); (2) local OpenAI-compatible recording proxy (`spike/recording_proxy.py`) tested against `--mock-upstream`; (3) `SPIKE_MODEL=scripted` mode in `spike/common.py` using verified REPL helper names only; (4) offline `P-4` inspection (`spike/p4_scripted_payload.py`) logging exact `FunctionModel` message roles/parts, image parts (`BinaryContent`), and `sensitive_data` redaction (`<secret:...>` vs DOM/JS). Say clearly that real HTTP payload verification happens at the lab.
- **Done when:** `P-0` passes in the container, proxy mock probe logs requests with redacted canaries, `U-04` offline inspection settles scripted message/image/secret payload behavior in `SPIKE_REPORT.md` & `EVIDENCE.md`, and `spike/test_proxy_unit` passes.
- **Verify:** `podman` run of `spike.test_proxy_unit`, `spike.p0_scripted_cdp`, `spike.p4_scripted_payload`, `spike.t1_1_proxy_probe --mock`.

### T1.2 — P-1 attach and P-2 request hold
- **Depends on:** T1.1
- **Evidence:** B-07b, B-08b, B-16, B-17; U-01, U-02.
- **Goal:** Prove browser-use can attach to a Saathi-launched Chromium, and that Saathi can hold submissions (runnable via `SPIKE_MODEL=scripted` for plumbing).
- **Files:** `spike/p1_attach.py`, `spike/p2_route_hold.py`.
- **Build:** P-1: Playwright launches headless Chromium with `--remote-debugging-port=<free port>` and opens `/sim-portal`; start `Browser(cdp_url=http://127.0.0.1:<port>, keep_alive=True)`; run `Agent` (`SPIKE_MODEL=scripted`) with a scripted task navigating/reading the page title while Playwright takes screenshots every second. Record: does the agent act on the existing page or open a new tab? do both connections coexist? P-2: add `context.route("**/*", handler)` that records and holds non-GET requests until released; run a scripted task that submits the sim-portal form with fake data; record whether the handler saw the POST and whether holding/continuing works.
- **Done when:** `SPIKE_REPORT.md` section for each probe states PASS/FAIL with logs and scripted-plumbing disclaimer; U-01 and U-02 are updated in `EVIDENCE.md`.
- **Verify:** the scripts and their outputs.
- **Don't:** use real portals or real data.

### T1.3a — P-6 YouTube verifier (no model)
- **Depends on:** T1.1
- **Evidence:** U-06.
- **Goal:** Prove "media is playing" can be checked reliably on YouTube from Saathi's side using Playwright only (no LLM).
- **Files:** `spike/p6_youtube_verifier.py`.
- **Build:** Playwright check that a `<video>` element exists, `paused == false` and `currentTime` advances over 3 s; note autoplay/consent problems.
- **Done when:** results are recorded in `SPIKE_REPORT.md`; U-06 updated in `EVIDENCE.md` and `TRACKER.md`.
- **Verify:** `spike/p6_youtube_verifier.py` and its output in the container.

### T1.3b — P-3 model comparison  **[AWAITING-LAB]**
- **Depends on:** T1.2, OQ-3 answered, lab LAN access
- **Evidence:** B-03, B-09; U-03.
- **Goal:** Compare `qwen3:14b` via Ollama `/v1` against a hosted model on the OQ-3 demo tasks.
- **Files:** `spike/p3_models.py`.
- **Build:** run the OQ-3 demo tasks (≥3 runs each) with local `qwen3:14b` via Ollama `/v1` and with one hosted model. Record per run: `is_done`, `is_successful`, `judgement`, steps, duration, `cost_usd`, errors, and whether Saathi's own check agrees.
- **Done when:** a results table is in `SPIKE_REPORT.md`; U-03 updated.
- **Verify:** scripts and the table.

### T1.4 — P-5 handoff timing and P-7 sequential runs
- **Depends on:** T1.2
- **Evidence:** B-06, B-07a, B-13, B-16; U-05, U-07.
- **Goal:** Settle how handoff awaits interact with `timeout`, and whether sequential `Agent` runs reuse one `Browser(keep_alive=True)` (runnable via `SPIKE_MODEL=scripted` for plumbing).
- **Files:** `spike/p5_handoff.py`, `spike/p7_sequential.py`.
- **Build:** P-5: register `request_handoff` as a custom tool that awaits an `asyncio.Event` for 120 s; run (`SPIKE_MODEL=scripted`) with `run(timeout=60)` and with `run(timeout=600)`; record whether waiting counts against the timeout and what the agent does (whether a real model chooses to call `request_handoff` stays `AWAITING-LAB`). P-7: two scripted `Agent`s one after another on one `Browser(keep_alive=True)`; confirm the second continues on the same page state.
- **Done when:** results in `SPIKE_REPORT.md` (with scripted-plumbing disclaimer); U-05 and U-07 updated.

### T1.G — Spike gate  **[automatic gate per D-017]**
- **Depends on:** T1.1, T1.2, T1.3a, T1.4 (`T1.3b` / `U-03` stay `AWAITING-LAB`)
- **Gate rule (`D-017`):** Continue automatically only if `U-01`, `U-02`, `U-05` and `U-07` are all `VERIFIED` (with `U-04` settled offline for scripted payloads and `U-06`/`U-09` `VERIFIED`). If any of `U-01, U-02, U-05, U-07` is `REFUTED` or still `pending`, **STOP** and report which of `D-003`, `D-005`, `D-006`, `D-011` it affects.
- **Agent does:** Summarize `SPIKE_REPORT.md` in `TRACKER.md` (`Phase reports`), verify all gate prerequisites in `EVIDENCE.md` and `verify_evidence.py`, and proceed to `T2.1` only if all four (`U-01, U-02, U-05, U-07`) are `VERIFIED`. Do not edit Accepted decisions (`DECISIONS.md` §B).

---

## Phase 2 — Engine abstraction (no behavior change)

### T2.1 — State contract test, then extract `LegacyEngine`
- **Depends on:** T1.G (approved)
- **Evidence:** S-01, S-11a-c, S-12, S-13, S-14.
- **Goal:** A safe seam for a second engine.
- **Files:** `tests/test_state_contract.py` (new, written FIRST), `saathi/orchestrator/engines/{__init__,base,legacy}.py` (new), `saathi/orchestrator/engine.py` (edit).
- **Build:** (1) golden test that pins the JSON schema of `TaskState` and the REST/WS routes; (2) define a `TaskEngine` protocol (`run(ctx)`); (3) move `_run_loop` into `LegacyEngine` verbatim; `TaskOrchestrator` selects an engine by `SAATHI_ENGINE` (default `legacy`).
- **Done when:** the contract test and all baseline tests pass before and after the move; `git diff` shows the loop body moved, not rewritten.
- **Verify:** `pytest`; `verify_evidence.py` (it may need a path update for the moved loop: update the check in the same commit and say so).
- **Don't:** change loop behavior; touch the frontend.

### T2.2 — `BrowserUseEngine` skeleton
- **Depends on:** T2.1
- **Evidence:** B-01, B-02, B-05, B-06; decisions D-001, D-004, D-005, D-010.
- **Files:** `saathi/orchestrator/engines/browser_use_engine.py`, `saathi/orchestrator/engines/factory.py`, `tests/test_browser_use_engine.py`.
- **Build:** build the `Agent` through an injectable `agent_factory` (so tests use a fake); start `agent.run(max_steps, timeout)` as an asyncio task; a `logging.Handler` on `'browser_use'` appends step messages and increments `current_step`; Master Stop cancels the task and closes the browser; map `AgentHistoryList` to `TaskStatus` (placeholder verdict: agent success → COMPLETED; error/timeout → FAILED). Set `ANONYMIZED_TELEMETRY=false` before importing browser-use.
- **Done when:** with a fake agent: RUNNING → COMPLETED, RUNNING → FAILED on exception, STOPPED on cancel, and steps appear in `messages`; no real browser needed.
- **Verify:** `pytest tests/test_browser_use_engine.py`.
- **Don't:** enable it by default; pass unknown kwargs to `Agent.run` (B-02).

### T2.3 — Read-only observer
- **Depends on:** T2.2, U-01 resolved
- **Evidence:** B-08b, S-11c; D-003, D-004.
- **Build:** a periodic task that reads screenshot/URL/title from Saathi's own Playwright connection and updates `TaskState` (`screenshot_b64`, `current_url`, `page_title`) and broadcasts. It must never act on the page.
- **Done when:** unit test with a fake page; `@pytest.mark.browser` test against the sim portal.

---

## Phase 3 — Handoffs and completion

### T3.1 — `request_handoff` tool
- **Depends on:** T2.2, U-05 resolved
- **Evidence:** B-07a, B-07b, S-14, S-11b; D-006.
- **Build:** register `request_handoff(kind, message)` via `@tools.action` (name must not be reserved, B-07a); it builds a `HandoffRequest` and awaits `_wait_for_handoff`; returns the user's answer as text. Add the instruction to `extend_system_message`.
- **Done when:** with a fake agent calling the tool: status goes RUNNING → AWAITING_HANDOFF → RUNNING and the UI-facing `pending_handoff` is set then cleared; Stop during a handoff ends cleanly.

### T3.2 — `CompletionReferee` and the `completion` field
- **Depends on:** T2.2, U-08 test
- **Evidence:** S-02, S-11a, B-03, B-11; D-007, D-008, D-009.
- **Build:** a pure function `evaluate_completion(history, judgement, verifier_result, stuck, timed_out) -> CompletionVerdict` implementing the D-008 table; add optional `completion` to `TaskState`; extend the contract test to prove the UI fields are unchanged and the new field is optional.
- **Done when:** table-driven tests cover every row of D-008 including disagreements; contract test passes.

### T3.3 — Verifiers and stuck detection
- **Depends on:** T3.2, U-06 resolved
- **Evidence:** S-09, S-04; D-007.
- **Build:** `verifiers/receipt.py` (reuse `inspect_page_signals`), `verifiers/page.py` (URL/text predicates), `verifiers/media.py` (YouTube playing, per P-6), `stuck.py` (no URL/DOM change for N seconds). A small registry picks verifiers from the task text/URL.
- **Done when:** unit tests with fake pages; browser-marked tests against fixtures.

### T3.4 — Safety wrapper
- **Depends on:** T2.2, U-02 resolved
- **Evidence:** B-04, B-08b, B-10, B-12, B-15; D-010, D-011, D-012.
- **Build:** a factory that always sets the LLM and browser explicitly; derives `allowed_domains`; installs the non-GET hold (if U-02 verified) wired to the `FINAL_SUBMIT` handoff; refuses to start unless a VM/container flag is set (`SAATHI_SANDBOXED=1`) for the `browser_use` engine.
- **Done when:** tests prove the engine refuses to start unsandboxed, domains are derived correctly, and (if D-011 holds) a held POST waits for approval.

---

## Phase 4 — Integration check

### T4.1 — End-to-end demo runs  **[human gate, AWAITING-LAB]**
- **Depends on:** T2.3, T3.1–T3.4, lab LAN access
- **Build:** run the OQ-3 demo tasks through the UI with `SAATHI_ENGINE=browser_use`, in the sandbox, fake data only. Record verdicts from all layers and where they disagreed.
- **Done when:** results table in `docs/browser-use/DEMO_REPORT.md`; the human decides whether to make it the default.

---

## Phase 5 — Lab handoff

### T5.1 — Lab run sheet
- **Depends on:** T3.4
- **Evidence:** D-016, OQ-1, OQ-2, OQ-3
- **Goal:** Provide a clean runbook for executing `T1.3b` and `T4.1` when at the lab.
- **Files:** `docs/browser-use/LAB_RUN.md` (new).
- **Build:** write `docs/browser-use/LAB_RUN.md` containing **only** the exact commands and environment variables needed to run `T1.3b` and `T4.1` at the lab, with **no caveat lists**.
- **Done when:** `docs/browser-use/LAB_RUN.md` exists with exact commands and env vars only (no caveats), `verify_evidence.py` and full test suite pass.
- **Verify:** read `docs/browser-use/LAB_RUN.md`, run `verify_evidence.py` and full test suite.

---

## Parked (do not start)
DF-1 UI display of verification · DF-2 legacy-engine quick fixes · DF-3 vault removal · DF-4 benchmark suite
