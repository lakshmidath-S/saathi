# Saathi vault build tracker

This file owns task status, blockers and verification evidence. Use [BUILD.md](BUILD.md) for the card and [the master plan](../VAULT_MASTER_PLAN.md) for product acceptance. Find the active task in the Status column. If none is active, take the first TODO whose prerequisites are DONE.

## Tasks

| Card | Deliverable | Prerequisites | Status | Evidence |
|---|---|---|---|---|
| [V0.1](BUILD.md#v01) | Establish the starting point | — | DONE | [V0.1 baseline](#v01-baseline) |
| [V1.1](BUILD.md#v11) | Shared field registry and profile schema | V0.1 | DONE | [V1.1 registry & schema](#v11-registry-and-schema) |
| [V1.2](BUILD.md#v12) | Encrypted profile, writes and automatic reopen | V1.1 | DONE | [V1.2 encrypted store](#v12-encrypted-store) |
| [V2.1](BUILD.md#v21) | Bounded session originals and upload identity | V0.1 | IN-PROGRESS | [Original checks](#v21-session-originals) · [mixed selection regression](#laptop-verification) |
| [V2.2](BUILD.md#v22) | PDF/image validation and page preparation | V2.1 | DONE | [V2.2 page preparation](#v22-page-preparation) |
| [V3.1](BUILD.md#v31) | Document-page transport to the vision role | V1.1, V2.2 | DONE | [V3.1 vision transport](#v31-vision-transport) |
| [V3.2](BUILD.md#v32) | Validated proposals with page provenance | V3.1 | DONE | [V3.2 proposal validation](#v32-proposal-validation) |
| [V4.1](BUILD.md#v41) | Group candidates and expose conflicts | V1.2, V3.2 | DONE | [V4.1 review grouping](#v41-review-grouping) |
| [V4.2](BUILD.md#v42) | Transactional confirmation and custom keys | V4.1 | DONE | [V4.2 transactional confirmation](#v42-transactional-confirmation) |
| [V5.1](BUILD.md#v51) | Live provider and field API in both launch modes | V4.2 | DONE | [V5.1 live provider & API](#v51-live-provider--api) |
| [V5.2](BUILD.md#v52) | Batch APIs and extraction lifecycle | V5.1 | DONE | [V5.2 batch workflow API](#v52-batch-workflow-api) |
| [V6.1](BUILD.md#v61) | In-app upload, processing and session files | V5.2 | DONE | [V6.1 upload & session UI](#v61-upload--session-ui) |
| [V6.2](BUILD.md#v62) | In-app review, conflict choice and profile editing | V6.1 | DONE | [V6.2 review & edit UI](#v62-review--edit-ui) |
| [V7.1](BUILD.md#v71) | Browser fills and field approvals | V5.2, V6.2 | DONE | [V7.1 browser fills](#v71-browser-fills) |
| [V7.2](BUILD.md#v72) | Browser attachments and file handoffs | V7.1 | DONE | [V7.2 browser attachments](#v72-browser-attachments) |
| [V8.1](BUILD.md#v81) | End-to-end rehearsal and demo runbook | V7.2 | DONE | [V8.1 rehearsal](#v81-rehearsal) |
| [V8.2](BUILD.md#v82) | Three-machine release demonstration | V8.1 | AWAITING-HUMAN | [V8.2 release check](#v82-three-machine-demo) |

## Updating a row

- Use **TODO**, **IN-PROGRESS**, **BLOCKED**, **AWAITING-HUMAN**, or **DONE**. Keep one IN-PROGRESS row per build at a time. A blocked row lists the concrete impediment and how to clear it. AWAITING-HUMAN names the outstanding observation or decision. Resume those rows when their condition is met.
- On start, set IN-PROGRESS. On handoff, record the last verified check and the next action. On completion, link the Evidence cell to a dated entry below. Include a commit if one exists, or the baseline revision plus changed paths for uncommitted work. An agent can finish a verified card without manufacturing a commit hash.
- Record exact commands and results, including failures, skips and zero-test discovery. If a regression invalidates completed evidence, reopen its row, retain the previous evidence and identify which dependent checks need rerunning. Mark affected rows according to what can still be demonstrated.

## Task evidence

Use a heading such as `### V0.1 baseline` below and link the row to `#v01-baseline`. For each entry record:

- Date, card, environment and code reference.
- Changed files or inspected entry points.
- Commands and actual pass/fail/skip counts. For a manual check, give the action, expected behavior, observed result and who observed it.
- Which acceptance conditions the results cover, remaining failures or external checks, and the next action if unfinished.

### Control files initialized

2026-12-10 · Source revision `6b8f80f` on `feat/saathi-desktop-interface`. Inspected the runtime provider, router, browser integration and available test modules. `node --test frontend/tests/task-stream.test.js` reported 1 pass, 0 failures and 0 skips. This is partial orientation evidence. The full Python suite, frontend build and launch checks belong to V0.1. No delivery card was marked complete.

### V0.1 baseline

2026-12-10 · V0.1 · Linux `7.3.4-300.fc45.x86_64` (`x86_64`) · Source revision `6b8f80f` on `feat/saathi-desktop-interface` (untracked `AGENTS.md` and `docs/`).
- **Tooling & environment:** Created `venv/` (`Python 3.15.2`, `FastAPI 0.166.0`, `Pydantic 2.14.4`, `Playwright 1.65.3` with cached `chromium-1255`, `pywebview 6.2.1`), installed `frontend/node_modules` (`Node v22.23.1`, `npm 10.9.8`). No `workers.local.json` present; `workers.json` configures `role: "vision"` with `model: "qwen3-vl:8b"` (`enabled: true`). OS user data root resolves via `XDG_DATA_HOME` (`~/.local/share`); automated tests will use temporary directories.
- **Inspected sources:** §2 modules (`saathi/vault/interface.py`, `saathi/api/server.py`, `saathi/desktop.py`, `main.py`, `saathi/workers/router.py`, `saathi/config.py`, `saathi/models.py`, `saathi/policy/engine.py`, `saathi/orchestrator/engine.py`, `saathi/browser/actions.py`, `saathi/sim_portal/routes.py`, `saathi/sim_portal/pan.py`, `frontend/src/App.jsx`, `frontend/src/api.js`, `frontend/src/components/LiveWorkspacePanel.jsx`, `frontend/src/components/ChatPanel.jsx`).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 8 passed, 0 failures, 0 skips (`test_pan_practice`, `test_task_completion`, `test_vision_controls`).
  - `node --test frontend/tests/task-stream.test.js`: 2 passed, 0 failures, 0 skips.
  - `npm --prefix frontend run build`: exited 0 (`38 modules transformed`, `dist/` built).
  - Headless smoke test (`SAATHI_PORTAL_URL=/sim-portal venv/bin/python main.py --headless-api`): `/api/health` 200, `/api/portals` 200, `/sim-portal` 200, `/` 200, `/api/vault` 13 fields; `ui_demo` task completed with receipt `SAATHI-INC-2026-84721`. Temporary `vault_data/` cleaned up afterward.
  - Native desktop smoke test (`venv/bin/python main.py`): FastAPI backend started, Qt platform plugin aborted (`rc=-6`, `Failed to create wl_display` / no display server in sandbox). Native window rendering and live LAN Ollama workers remain unverified here and are deferred to desktop/V8.2 hardware checks.
- **Milestone V0 exit:** Baseline established; proceeding to V1.1.

### V1.1 registry and schema

2026-12-10 · V1.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/models.py](../../saathi/models.py), [saathi/vault/registry.py](../../saathi/vault/registry.py), [saathi/vault/interface.py](../../saathi/vault/interface.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_store.py](../../tests/test_vault_store.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_store.py' -v`: 5 passed, 0 failures, 0 skips (covers all 13 predefined names and `ReferenceVault` compatibility, zero occupied fields on fresh profile / predeclared custom keys, leading-zero string preservation, unambiguous ISO date validation, rejection of drafts/documents/previews/raw responses in `ConfirmedProfile`, and alias/custom-key collision validation).
- **Next:** Implement V1.2 encrypted profile persistence, OS key provider, and atomic insert-if-absent / revision-checked edits.

### V1.2 encrypted store

2026-12-10 · V1.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [requirements.txt](../../requirements.txt), [saathi/vault/store.py](../../saathi/vault/store.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_store.py](../../tests/test_vault_store.py).
- **OS key provider selection:** `OSKeyringKeyProvider` adapts Python `keyring` (`SecretService.Keyring` on Linux Secret Service; `Windows.WinVaultKeyring` on Windows Credential Manager) and explicitly rejects `fail`/`null`/plaintext backends. In this headless sandbox, `keyring.get_keyring()` resolves to `fail.Keyring` (rejected cleanly); live Linux Secret Service and Windows Credential Manager checks remain pending for V8.2.
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_store.py' -v`: 10 passed, 0 failures, 0 skips (covers fresh-instance reopen, zero plaintext canary on disk, leading-zero preservation, insert-if-absent skipping occupied keys, missing/wrong key, tampered ciphertext, unsupported envelope/schema versions, failed atomic write preserving last ciphertext & revision, second-controller writer lock conflict, concurrent thread optimistic revision checks, and unavailable/mocked OS keyring adapters).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 18 passed, 0 failures, 0 skips.
- **Milestone V1 exit:** Confirmed profile persists encrypted, survives restart automatically, and preserves last readable ciphertext on any read/write failure. Proceeding to V2.1.

### V2.1 session originals

2026-12-10 · V2.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/documents.py](../../saathi/vault/documents.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_documents.py](../../tests/test_vault_documents.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_documents.py' -v`: 3 passed, 0 failures, 0 skips (covers duplicate display names getting distinct opaque IDs, exact byte preservation, mixed upload isolation, idempotent retries, replacement-byte rejection with 409 conflict, aggregate capacity enforcement, explicit document removal, and handle expiry across fresh controller instances without touching user source files).
- **Next:** Implement V2.2 PDF/image validation, EXIF orientation, page rendering, and bounded previews.

### V2.2 page preparation

2026-12-10 · V2.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [requirements.txt](../../requirements.txt), [saathi/vault/pages.py](../../saathi/vault/pages.py), [saathi/vault/documents.py](../../saathi/vault/documents.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_documents.py](../../tests/test_vault_documents.py).
- **Recorded limits (`DocumentLimits`):** 10 files/batch, 20 MiB/file, 100 MiB/session originals, 20 pages/PDF, 32 MP/decoded image, 2,400 px rendered long edge, 1,200 px preview long edge. `pillow 13.0.0` + `pypdfium2 5.15.2` installed.
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_documents.py' -v`: 5 passed, 0 failures, 0 skips (covers rotated JPEG EXIF orientation, multipage PDF rendering with page 2 preview, exact original attachment bytes, password-protected PDF, corrupt PDF, extension/MIME type mismatch, page-count cap, pixel cap, and bounded downscaling).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 23 passed, 0 failures, 0 skips.
- **Milestone V2 exit:** Session originals retain exact bytes, page 2 previews render with per-page resource cleanup, and handles expire across fresh controller instances. Proceeding to V3.1.

### V3.1 vision transport

2026-12-10 · V3.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/models.py](../../saathi/models.py), [saathi/workers/router.py](../../saathi/workers/router.py), [saathi/workers/__init__.py](../../saathi/workers/__init__.py), [tests/test_vault_vision.py](../../tests/test_vault_vision.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_vision.py' -v`: 2 passed, 0 failures, 0 skips (covers targeting vision worker only with `qwen3-vl:8b`, temperature 0, non-streamed JSON schema, single page image, zero browser tools, zero saved values, zero calls to reasoning worker, plus disabled worker, missing model config/404, unreachable host, timeout, and malformed schema errors).
  - `venv/bin/python -m unittest discover -s tests -p 'test_vision_controls.py' -v`: 2 passed, 0 failures, 0 skips.
- **Next:** Implement V3.2 proposal validation, page provenance binding, uncertainty preservation, and extraction pipeline without profile writes.

### V3.2 proposal validation

2026-12-10 · V3.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/extraction.py](../../saathi/vault/extraction.py), [saathi/vault/registry.py](../../saathi/vault/registry.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_vision.py](../../tests/test_vault_vision.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_vision.py' -v`: 4 passed, 0 failures, 0 skips (covers blank page empty candidate lists, placeholder/OTP filtering, ambiguous numeric date preservation, unambiguous named-month date ISO normalization, wrong-person/relative role handling, invalid/unsupported identifier demotion/flagging, partial page timeout alongside surviving pages, and cancellation discarding late results without touching any profile writer).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 27 passed, 0 failures, 0 skips.
- **Milestone V3 exit:** Document-page extraction uses only the configured vision role, validates structured proposals with page provenance, preserves uncertainty, and writes zero confirmed profile data. Proceeding to V4.1.

### V4.1 review grouping

2026-12-10 · V4.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/review.py](../../saathi/vault/review.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_review.py](../../tests/test_vault_review.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_review.py' -v`: 1 passed, 0 failures, 0 skips (verifies reversed file/page completion order yields identical review groups, collapsed identical values with merged file/page provenance, distinct conflicting alternatives with no preselected winner, immediate skipping of saved keys, alias mapping, and reviewable surviving pages alongside a failed page).
- **Next:** Implement V4.2 transactional confirmation, partial review, custom-key approval/mapping, idempotent retries, and batch lifecycle management.

### V4.2 transactional confirmation

2026-12-10 · V4.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/review.py](../../saathi/vault/review.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [tests/test_vault_review.py](../../tests/test_vault_review.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_review.py' -v`: 3 passed, 0 failures, 0 skips (covers partial review preserving unresolved groups, explicit correction of ambiguous dates, colliding custom-key rejection, dismiss/skip no-ops leaving revision unchanged, `approve_custom` and `map_existing`, idempotent cached and uncached duplicate confirmations, first-confirmation-wins across concurrent batches, intervening manual edit precedence, stale generation rejection, canceled-batch zero-write enforcement, and automatic confirmed-profile reopen on restart without drafts).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 30 passed, 0 failures, 0 skips.
- **Milestone V4 exit:** Extraction alone never modifies the profile, every ambiguous or new field requires explicit human confirmation, and concurrent/replay/cancel edge cases preserve profile integrity. Proceeding to V5.1.

### V5.1 live provider & API

2026-12-10 · V5.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/provider.py](../../saathi/vault/provider.py), [saathi/vault/store.py](../../saathi/vault/store.py), [saathi/vault/__init__.py](../../saathi/vault/__init__.py), [saathi/models.py](../../saathi/models.py), [saathi/orchestrator/engine.py](../../saathi/orchestrator/engine.py), [saathi/desktop.py](../../saathi/desktop.py), [saathi/api/server.py](../../saathi/api/server.py), [tests/test_vault_api.py](../../tests/test_vault_api.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_api.py' -v`: 4 passed, 0 failures, 0 skips (covers empty first profile with zero reference seeding, retired bulk reveal, `GET /api/vault/fields/{key}` single-field reveal, `PUT /api/vault/fields/{key}` revision check and 409 stale-edit rejection, failed-save recovery, unavailable keyring + `POST /api/vault/retry`, shared vault instance between API and orchestrator, automatic reopen across two independent FastAPI lifespans, and both `--headless-api` and `launch_desktop_app()` startup/shutdown modes).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 34 passed, 0 failures, 0 skips.
- **Next:** Implement V5.2 batch, upload, extraction, polling, preview, confirmation, cancel, and removal endpoints.

### V5.2 batch workflow API

2026-12-10 · V5.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/vault/review.py](../../saathi/vault/review.py), [saathi/api/server.py](../../saathi/api/server.py), [tests/test_vault_api.py](../../tests/test_vault_api.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_api.py' -v`: 6 passed, 0 failures, 0 skips (covers `POST /api/vault/batches`, streaming `PUT /api/vault/batches/{id}/files/{file_id}` with mixed valid/corrupt uploads, `POST /extract` and retry of failed page only without repeating completed pages, `GET /api/vault/batches/{id}` responsive polling during blocked worker calls, `GET /api/vault/documents/{id}/pages/{page}` non-cacheable PNG preview, `POST /confirm` with `review_generation` check and idempotent replay, `DELETE /batches/{id}` cancellation discarding late worker results, `DELETE /documents/{id}` invalidating preview while preserving confirmed fields, restart expiration of old handles, log-leak absence, and existing `/api/workers`, `/api/portals`, `/api/tasks/*`, `/sim-portal` routes).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 36 passed, 0 failures, 0 skips.
- **Milestone V5 exit:** Both real launch paths replace `ReferenceVault` with the controller-owned encrypted vault, retire bulk raw reveal, and expose the full §4 HTTP lifecycle. Proceeding to V6.1.

### V6.1 upload & session UI

2026-12-10 · V6.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [frontend/src/api.js](../../frontend/src/api.js), [frontend/src/App.jsx](../../frontend/src/App.jsx), [frontend/src/components/VaultPanel.jsx](../../frontend/src/components/VaultPanel.jsx), [frontend/src/components/LiveWorkspacePanel.jsx](../../frontend/src/components/LiveWorkspacePanel.jsx), [frontend/src/components/ChatPanel.jsx](../../frontend/src/components/ChatPanel.jsx), [saathi/vault/provider.py](../../saathi/vault/provider.py), [frontend/tests/vault-client.test.js](../../frontend/tests/vault-client.test.js), [tests/test_vault_ui.py](../../tests/test_vault_ui.py).
- **Checks:**
  - `node --test frontend/tests/*.test.js`: 5 passed, 0 failures, 0 skips (`task-stream.test.js` + `vault-client.test.js` covering binary `PUT` headers, error parsing, and session-change detection).
  - `npm --prefix frontend run build`: exited 0 (`39 modules transformed`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_ui.py' -v`: 1 passed, 0 failures, 0 skips (Playwright against served `frontend/dist`: single multi-file picker with mixed PNG/corrupt PDF, tab switching mid-extraction, browser refresh preserving session docs & batch, retry of failed extraction item, manual edit, and controller restart expiring session files while keeping saved profile).
- **Next:** Implement V6.2 in-app review UI with source page previews, conflict chooser, custom-key approval/mapping/dismissal, keyboard controls, and minimum-size window check.

### V6.2 review & edit UI

2026-12-10 · V6.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [frontend/src/components/ReviewSection.jsx](../../frontend/src/components/ReviewSection.jsx), [frontend/src/App.jsx](../../frontend/src/App.jsx), [tests/test_vault_ui.py](../../tests/test_vault_ui.py).
- **Checks:**
  - `node --test frontend/tests/*.test.js`: 5 passed, 0 failures, 0 skips.
  - `npm --prefix frontend run build`: exited 0 (`40 modules transformed`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_ui.py' -v`: 2 passed, 0 failures, 0 skips (covers page 2 preview blob loading/revocation, conflicting address selection with zero preselected winner via keyboard Space, keyboard Enter acceptance, custom-key approval vs dismissal, manual profile edit + persistence verification, and zero horizontal overflow at native window minimum size `1024x680`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: 38 passed, 0 failures, 0 skips.
- **Milestone V6 exit:** Users can complete the full upload, review, conflict resolution, custom-key approval, and profile edit journey inside the real built React app with no CLI or stub controls. Proceeding to V7.1.

### V7.1 browser fills

2026-12-10 · V7.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/browser/actions.py](../../saathi/browser/actions.py), [saathi/policy/engine.py](../../saathi/policy/engine.py), [saathi/orchestrator/engine.py](../../saathi/orchestrator/engine.py), [saathi/workers/router.py](../../saathi/workers/router.py), [tests/test_vault_browser.py](../../tests/test_vault_browser.py).
- **Checks:**
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_browser.py' -v`: 2 passed, 0 failures, 0 skips (covers local form filling of non-default `"Agriculture"` occupation `<select>`, ISO date `"1994-08-21"`, leading-zero PIN `"057001"`, one-off `MISSING_INFO` without saving to vault, sensitive-field approval & refusal, approval binding across form navigation, unresolved `<select>` option error without leaking value, and absence of raw profile values in planner prompts, `step_logs`, and `messages`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_task_completion.py' -v`: 2 passed, 0 failures, 0 skips.
  - `venv/bin/python -m unittest discover -s tests -p 'test_pan_practice.py' -v`: 4 passed, 0 failures, 0 skips.
- **Next:** Implement V7.2 document-role separation, in-memory Playwright attachment uploads bound to exact session file and target, and missing/expired file handoffs.

### V7.2 browser attachments

2026-12-10 · V7.2 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [saathi/models.py](../../saathi/models.py), [saathi/vault/provider.py](../../saathi/vault/provider.py), [saathi/browser/actions.py](../../saathi/browser/actions.py), [saathi/policy/engine.py](../../saathi/policy/engine.py), [saathi/orchestrator/engine.py](../../saathi/orchestrator/engine.py), [frontend/src/components/ChatPanel.jsx](../../frontend/src/components/ChatPanel.jsx), [frontend/src/App.jsx](../../frontend/src/App.jsx), [tests/test_vault_browser.py](../../tests/test_vault_browser.py).
- **Checks:**
  - `node --test frontend/tests/*.test.js`: 5 passed, 0 failures, 0 skips.
  - `npm --prefix frontend run build`: exited 0 (`40 modules transformed`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_browser.py' -v`: 4 passed, 0 failures, 0 skips (covers two same-role originals triggering `MISSING_DOCUMENT` selection and exact multipart byte match, document approval refusal, expired-handle reselection without `attempts` false lockup, navigation invalidation, and end-to-end `/sim-portal` completion with reviewed fields + attachments + OTP `482910` -> `SAATHI-INC-2026-84721`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_task_completion.py' -v`: 2 passed, 0 failures, 0 skips.
  - `venv/bin/python -m unittest discover -s tests -p 'test_pan_practice.py' -v`: 4 passed, 0 failures, 0 skips.
- **Milestone V7 exit:** Supported local workflows complete end-to-end using reviewed fields, non-default options, missing-info/missing-document handoffs, exact in-memory session file attachments, and independent PAN practice flow. Proceeding to V8.1.

### V8.1 rehearsal

2026-12-10 · V8.1 · Baseline `6b8f80f` + uncommitted edits.
- **Changed files:** [tests/test_vault_e2e.py](../../tests/test_vault_e2e.py), [README.md](../../README.md).
- **Real vs. mocked in `test_vault_e2e.py`:**
  - *Real:* Built `frontend/dist` React UI, FastAPI control plane (`create_app`), `LocalVaultProvider` (`EncryptedProfileStore`, `SessionDocumentStore`, `PageExtractor`, `BatchReviewManager`), Pillow/PDFium rendering (`identity_bundle.pdf` 2-page PDF + `income_photo.jpg` EXIF-rotated JPEG), Playwright Chromium, `PolicyEngine`, `TaskOrchestrator`, and `/sim-portal`.
  - *Mocked / synthetic:* `InMemoryKeyProvider` (sandbox has `fail.Keyring`), `httpx.AsyncClient.post` fake `/api/chat` transport returning deterministic structured JSON for the 3 rendered pages (`SYNTHETIC_ANSWER_KEY` in `tests/test_vault_e2e.py`), and `ui_demo` task walker for `/sim-portal`.
- **Checks (post-final-edit):**
  - `node --test frontend/tests/*.test.js`: 5 passed, 0 failures, 0 skips.
  - `npm --prefix frontend run build`: exited 0 (`40 modules transformed`).
  - `venv/bin/python -m unittest discover -s tests -p 'test_vault_e2e.py' -v`: 1 passed, 0 failures, 0 skips (18.188s).
  - `venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`: **43 passed, 0 failures, 0 skips** (53.474s across `test_pan_practice`, `test_task_completion`, `test_vault_api`, `test_vault_browser`, `test_vault_documents`, `test_vault_e2e`, `test_vault_review`, `test_vault_store`, `test_vault_ui`, `test_vault_vision`, `test_vision_controls`).

### V8.2 three-machine demo

2026-12-10 · V8.2 · Status: **AWAITING-HUMAN**.
- **Verified locally (pre-hardware):** `ollama` CLI `0.40.21` present, but no local Ollama daemon (`ConnectError [Errno 111]`), no `workers.local.json` LAN worker endpoints, no graphical display (`wl_display` unavailable for native `pywebview`), `keyring.get_keyring()` resolves to `fail.Keyring` in headless sandbox, and no Windows host is available here.
- **Remaining manual / live-machine work:** Run the scripted live fixture matrix across the actual controller (Windows Credential Manager and/or desktop Linux Secret Service), Reasoning worker (`qwen3:14b`), and Vision worker (`qwen3-vl:8b`), then fill the Release evidence table below.

### Laptop verification

2026-12-10 · Current working tree on `6b8f80f`. The implementation includes untracked source and tests. Transfer the complete verified revision to the lab.

- **V2.1 reopened.** A synthetic call to `SessionDocumentStore.register_batch` with a 100-byte test limit and declared sizes 16 and 101 returned `file_too_large` with zero batches registered. The UI sends all selected sizes in one registration call. The documented per-file failure behavior is missing for this case. Until corrected, remove the oversized file and select the valid files again. After correction rerun document, batch API and UI checks, including this specific mixed selection.
- **Frontend.** `npm --prefix frontend run build` completed (40 modules). `node frontend/tests/task-stream.test.js` and `node frontend/tests/vault-client.test.js` passed 2 and 3 cases respectively with zero skips.
- **Python.** The restricted sandbox prevented loopback sockets. With Chromium and loopback available, the initial full run produced 47 passes and one E2E navigation timeout. Configured the rehearsal to open the local simulator and wait for the required UI controls. `venv/bin/python -m unittest discover -s tests -p 'test_*.py'` then passed 48/48 in 56.012 seconds with zero skips, including five offline checks of the laptop smoke tool. The mixed oversized selection above was checked separately.
- **Laptop vision.** `venv/bin/python -m tools.openrouter_vault_smoke --dry-run` prepared one synthetic page with zero HTTP requests. The optional live invocation is documented in the README. No OpenRouter API key was available and no hosted model result is claimed.
- **Free hosted rehearsal.** The owner observed HTTP 402 with the previous Qwen default. The laptop tool now defaults to `openrouter/free` and accepts explicitly pinned `:free` model IDs. All five smoke-tool tests and the offline dry run passed. A live extraction on the free route is pending.
- **Linux storage.** A disposable private D-Bus session with gnome-keyring exercised the real Secret Service backend. One Python process stored a synthetic field, and a second process reopened the encrypted profile and matched it. The synthetic value was absent from the ciphertext. The target desktop session, Windows backend, and both lab model calls remain pending.

- **Laptop model selection.** The interactive OpenRouter demo now prompts for a free vision model after obtaining the API key. A blank answer uses `openrouter/free`. Verified that a pinned free model reaches the extraction request and that the regular controller selects Ollama even with an OpenRouter API key in its environment. Eight hosted-tool tests and four vision tests passed using mocked transport.

## Blockers and owner decisions

- **Laptop Vault-tab test.** For a hosted synthetic-document rehearsal launch `venv/bin/python -m tools.openrouter_vault_demo` and open the loopback URL on port 8011. This runs the built Vault tab with a disposable encrypted profile and temporary worker settings. The browser regression selected a synthetic image, observed the hosted-provider banner, verified one mocked request to `openrouter/free`, and reached a pending proposal with no confirmed field. After correcting the browser test selector, the full local Python suite passed 50/50 in 58.275 seconds, including the six offline smoke/isolation checks. Five frontend cases and the production build also passed. Live hosted inference and V8.2 lab evidence are separate checks.

- **V8.2 hardware & OS credential-store observation needed (2026-12-10):** Automated rehearsal (V8.1) passed 43/43 Python tests and 5/5 frontend tests, but live LAN workers (`qwen3:14b`, `qwen3-vl:8b`), native `pywebview` window rendering, Linux Secret Service (`SecretService.Keyring`), and Windows Credential Manager (`WinVaultKeyring`) cannot be exercised inside this headless Linux sandbox.
  - *Exact action needed:* Run Saathi on the target controller + LAN worker machines following [README.md](../../README.md#demo-steps-vault--local-income-certificate-simulator) with synthetic fixtures, record Ollama version/model tags, per-page and batch timings, pre-review extraction accuracy vs. answer key, OS keyring restart verification on Linux/Windows, and update **Release evidence** below.

## Release evidence

Fill this section during V8.1–V8.2. Link to it from both task rows. Use synthetic fixtures and report counts or outcomes here.

| Check | Result |
|---|---|
| Automated UI → extraction → review → local form, with transport identified | **PASS (V8.1 rehearsal):** `test_vault_e2e.py` passed (`43/43` Python, `5/5` Node, `npm run build` green) using real React build, FastAPI, Playwright, `/sim-portal`, `InMemoryKeyProvider`, and fake `httpx.AsyncClient.post` Ollama `/api/chat` transport. |
| Real controller, reasoning worker, vision worker, model tag/version, OS and credential backend | **PENDING (V8.2 AWAITING-HUMAN):** Local sandbox has `ollama` CLI `0.40.21` (daemon offline), `fail.Keyring`, and no LAN workers or Windows host. |
| Synthetic dataset and expected fields, correct/missing/wrong/extra proposals before review, role errors | **V8.1 rehearsal:** `SYNTHETIC_ANSWER_KEY` in `tests/test_vault_e2e.py` (10 expected fields + 1 skipped existing + 1 address conflict + 1 custom key). **V8.2 live `qwen3-vl:8b` counts:** Pending. |
| Per-page timings and total batch time | **PENDING (V8.2 AWAITING-HUMAN):** Live `qwen3-vl:8b` timings required. |
| Conflict choice, custom-key approval, saved-key skips, manual edit, silent overwrite/auto-approval counts | **V8.1 rehearsal:** Conflict resolved (`88 Park Street`), custom key approved (`custom_membership_code`), saved key skipped (`mobile_number`), 0 silent overwrites, 0 auto-approvals. **V8.2 live run:** Pending. |
| Actual form values verified, approvals exercised, exact attachment bytes matched | **V8.1 rehearsal & V7.2:** Receipt `SAATHI-INC-2026-84721` verified; `test_vault_browser.py` verified exact multipart attachment bytes, non-default occupation, ISO date, and all policy approvals. **V8.2 live run:** Pending. |
| Fresh controller opens confirmed profile automatically, old handles/drafts expire, user source files survive | **V8.1 rehearsal:** Confirmed 10/14 fields + `custom_membership_code` reopened automatically across controller restart; session docs dropped to `0`; synthetic PDF/JPEG source bytes unchanged. **V8.2 OS-keyring restart:** Pending. |
| Platforms exercised, untested platforms and remaining limitations | **Exercised (automated/sandbox):** Linux `7.3.4-300.fc45.x86_64` headless controller & Playwright Chromium (`InMemoryKeyProvider`). **Untested:** Graphical Linux desktop (`pywebview` + Secret Service), Windows (`WinVaultKeyring` + `Saathi.bat`), and live 3-machine LAN Ollama (`qwen3:14b`, `qwen3-vl:8b`). |
