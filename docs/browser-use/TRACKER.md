# TRACKER — Saathi × browser-use integration

**Created:** 2026-12-09
**Evidence pinned to:** Saathi commit `6b8f80fcbe639631808893c00f9d0088b996fe65`, browser-use `1.0.12`
**Last updated:** 2026-12-11 (agent: T1.4 DONE — P-5 handoff timing & P-7 sequential reuse verified)
**Current task:** T1.G (automatic spike gate per D-017)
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
| T1.G | Spike gate **[automatic gate per D-017]** | T1.1, T1.2, T1.3a, T1.4 | TODO | Automatic gate (`D-017`): continue only if `U-01, U-02, U-05, U-07` are all `VERIFIED` (`U-03` stays `pending: lab`). |

### Phase 2 — Engine abstraction

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T2.1 | State contract test, then extract `LegacyEngine` | T1.G | TODO | — |
| T2.2 | `BrowserUseEngine` skeleton | T2.1 | TODO | — |
| T2.3 | Read-only observer | T2.2, U-01 | TODO | — |

### Phase 3 — Handoffs and completion

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T3.1 | `request_handoff` tool | T2.2, U-05 | TODO | — |
| T3.2 | `CompletionReferee` and `completion` field | T2.2 | TODO | — |
| T3.3 | Verifiers and stuck detection | T3.2, U-06 | TODO | — |
| T3.4 | Safety wrapper | T2.2, U-02 | TODO | — |

### Phase 4 — Integration check

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T4.1 | End-to-end demo runs **[human gate]** | T2.3, T3.1–T3.4, lab | AWAITING-LAB | Needs lab LAN Ollama worker |

### Phase 5 — Lab handoff

| ID | Title | Depends | Status | Evidence / notes |
|---|---|---|---|---|
| T5.1 | Lab run sheet (`docs/browser-use/LAB_RUN.md`) | T3.4 | TODO | Exact commands and env vars for `T1.3b` and `T4.1` only (no caveats) |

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
| U-08 | Optional `completion` field does not break the UI | T3.2 | pending | | |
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
| 2026-12-11 | T1.4 | Ran `P-7` (`spike/p7_sequential.py`) & `P-5` (`spike/p5_handoff.py`) in `podman` (`SPIKE_MODEL=scripted`): verified sequential `Browser(keep_alive=True)` state reuse and `120s` handoff vs `timeout=60`/`600`; settled `U-05` & `U-07` | pending | 35 ok, 0 FAILED | DONE |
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

_(Agent writes a short report at each gate: what exists, what is verified, what is still unverified, risks.)_
