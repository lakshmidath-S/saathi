# Vault build cards

Pick the task from [TRACKER.md](TRACKER.md). Each card covers part of the corresponding V0–V8 milestone in [the master plan](../VAULT_MASTER_PLAN.md) §5. Read that milestone's **Verify** and **Exit** items along with the card. When completing the last card of a milestone, check the entire milestone against its exit criteria and record the result in the tracker.

## Running the checks

Run commands from the Saathi root using its Python environment. [README.md](../../README.md) has setup and launch commands. For a Python test file named below, run `python -m unittest discover -s tests -p 'test_vault_store.py' -v`, replacing the filename with the exact name on the card. Files beginning with `test_vault_` are planned deliverables. Verify that the named tests ran, inspect skips, and record counts. A zero-test result does not verify a task. Rerun affected existing tests as well. Frontend checks use `node --test frontend/tests/*.test.js` and `npm --prefix frontend run build`.

Use a temporary profile, synthetic fixtures and a fake vision transport for automated checks. For V8.2 use the configured machines and actual model. Put evidence and unfinished work in the tracker. Each card can be resumed at its first unverified check.

### V0.1

**Establish the starting point.** Inspect the sources in master plan §2, tracked branch and working tree, dependency files and current tests. Record platform, tool versions, test-data directory, launch mode and configured vision role. Keep worker addresses and credentials out of the report.

**Verify** with `python -m unittest discover -s tests -p 'test_*.py' -v`, `node --test frontend/tests/task-stream.test.js` and `npm --prefix frontend run build`. Smoke-test the native launcher and headless controller from the README against the local simulator with synthetic inputs. Record what actually launched and what each baseline command returned, including pre-existing failures or unavailable prerequisites.

### V1.1

**Define the shared profile.** Start in `saathi/vault/interface.py` and `saathi/models.py`. Separate the 13 existing field definitions from saved values. Define schema version, revision, typed definitions, confirmed fields and approved custom definitions. Preserve compatibility with the current provider during the refactor.

**Verify** in `test_vault_store.py` that all 13 existing names are recognized, a new profile has zero occupied fields, identifiers preserve leading zeros, and draft values, documents and preview data are outside the persisted schema.

### V1.2

**Persist confirmed changes.** Add the key provider and authenticated encrypted store under `saathi/vault/`. Implement automatic open, atomic insert-if-absent, revision-checked manual edit and a single writer. Add the dependencies used. Preserve the last readable ciphertext on failure.

**Verify** in `test_vault_store.py` with master plan V1's failure matrix. Include fresh-instance reopen, an existing file with a missing key, tampering, failed write, concurrent attempts and the absence of a plaintext canary on disk. Identify the OS key provider and record which real platforms still need the V8.2 check.

### V2.1

**Retain session originals.** Implement bounded batch registration, opaque IDs, streaming byte limits, exact original bytes, and explicit removal under `saathi/vault/`. File identity must survive duplicate display names.

**Verify** in `test_vault_documents.py` that mixed uploads have independent results, identical retries are safe, replacement bytes are rejected for an accepted ID, and aggregate capacity holds. A new controller instance must lose all handles while the user's source files survive.

### V2.2

**Prepare pages.** Add PDF rendering, image decoding and orientation, type validation and bounded previews. Exercise per-file/page failures and resource limits from master plan §3.

**Verify** in `test_vault_documents.py` with a rotated photo, a multipage scanned PDF including page 2, corrupt and protected files, type mismatch and oversized inputs. Compare attachment bytes with the synthetic source after rendering. Record actual limits.

### V3.1

**Connect the vision worker.** Extend `saathi/workers/router.py` using the existing role/worker settings. Add a document-page call that sends an image to the selected vision worker using the structured contract in §3. Keep the existing browser-control vision method working.

**Verify** in `test_vault_vision.py` and `test_vision_controls.py`. Inspect mocked requests for the selected role/model, schema, image, and absence of saved values and browser tools. Exercise disabled worker, missing model, unreachable host and timeout. Assert zero document requests to the reasoning worker.

### V3.2

**Validate proposals.** Parse known-key and suggested-key variants, bind candidates to the actual page, and handle malformed or empty results. Preserve uncertainty for human review. No extraction path may write confirmed data.

**Verify** in `test_vault_vision.py` across layouts. Cover blank pages, bad schema, wrong person/field, ambiguous dates, unsupported identifiers, page cancellation and partial failure. Match expected candidates to synthetic page evidence.

### V4.1

**Group review choices.** Combine repeated evidence, map aliases to shared keys, skip occupied keys, and expose one choice group per unsaved field. Keep distinct candidates and all relevant file/page references.

**Verify** in `test_vault_review.py` by reversing file/page completion order. Distinct values must both appear with sources and no selected winner. Identical values collapse, and a failed page leaves successful pages reviewable.

### V4.2

**Commit explicit choices.** Implement partial review, corrections, skip, custom-key approval/mapping and transactional merge through V1.2. Recheck occupied keys at write time. Handle stale, duplicate and overlapping confirmations.

**Verify** in `test_vault_review.py` with master plan V4's concurrency and restart cases. Assert exact saved contents, no revision change on a no-op, preservation of manual edits, and zero writes from canceled batches or rejected suggestions.

### V5.1

**Replace the runtime provider.** Wire one controller-owned instance into FastAPI and the orchestrator in both launch modes. Implement storage readiness, masked summary, deliberate single-field reveal/edit and revision checks from §4. Remove demo seeding and bulk reveal from the running app.

**Verify** in `test_vault_api.py` across independent app lifespans and both startup paths. Demonstrate an empty first profile, automatic reopen, unavailable keyring, stale edit and failed-save recovery. Show that the API and orchestrator use the same saved field.

### V5.2

**Expose the document workflow.** Add the batch, upload, extraction, polling, preview, confirmation, cancel and removal endpoints in §4 before the SPA fallback. Keep jobs responsive, validate ownership and generations, and ignore late results.

**Verify** in `test_vault_api.py` through HTTP with a fake worker. Cover mixed uploads, partial failures and retries, status reads during extraction, repeat confirmation, restart, invalid/expired IDs and cancellation during a worker call. Exercise existing task, worker and simulator routes after cutover.

### V6.1

**Upload in the real Vault tab.** Extend the existing React app and API client. Add a multiple-file chooser, per-file progress, session originals and retry/removal. Handle binary requests, offline workers, tab navigation, polling cleanup and session changes.

**Verify** with the frontend checks above and `test_vault_ui.py` against the served React build. Use one picker action for a mixed batch. Switch tabs during extraction, refresh, retry a failed item, and restart the controller. Assert which items survive each action.

### V6.2

**Review and manage the profile.** Show source pages, conflicting candidates, explicit new-key approval, accept/correct/skip, saved fields and manual edit. Preserve state across handoffs. Make empty, offline and error states actionable.

**Verify** with the frontend checks and `test_vault_ui.py`. Choose between two addresses, accept and reject different proposed keys, manually edit a saved value, exercise keyboard controls, and check the native window's minimum size. The full selection-to-confirmation flow must work in the actual UI.

### V7.1

**Fill from confirmed keys.** Update the browser executor, policy, orchestrator, reasoning/demo tools and relevant handoff UI. Resolve values locally for text, date and select controls. Remove the fixed occupation and preserve missing/sensitive-field approvals and one-off entry.

**Verify** in `test_vault_browser.py`, `test_task_completion.py` and `test_pan_practice.py`. On the local form, exercise a non-default occupation, ISO date, missing value, sensitive approval and refusal, and navigation after approval. Assert chosen form values while keeping the planner and task logs free of raw profile values.

### V7.2

**Attach the chosen original.** Bind approval to the exact session file and form target. Resolve document roles separately from individual file IDs. Use in-memory Playwright file payloads and present a file chooser for missing or expired documents.

**Verify** in `test_vault_browser.py` and rerun both V7.1 regression modules. With two same-role originals, assert exact received bytes, refusal handling, expired-file reselection and navigation invalidation. Run the local form with reviewed fields and an attachment.

### V8.1

**Rehearse and document the release.** Exercise a synthetic batch through the actual API, built UI, deterministic fake vision transport, real browser and local simulator. Update the README with setup, profile/key location, supported formats, attachment lifetime, failures and demo steps.

**Verify** with the full Python suite, all frontend tests and production build from V0/V6. Include a discoverable end-to-end test. Record which components were real, what was mocked, totals, skips and unresolved failures. Record the synthetic fixture answer key in test code or fixtures.

### V8.2

**Demonstrate on all three machines.** Follow master plan V8's live fixture matrix. Select **Ollama Workers** in the controller before starting the browser task. Record a document-page inference on the vision host and a browser-planning inference on the reasoning host, using model tags and counts only. Upload together, review disagreements, fill the local form, attach the original, restart, reopen saved fields and try the expired attachment. Check the OS key backend on available target platforms and explicitly name any untested platform.

**Verify** by recording the tested configuration/model, pre-review extraction counts against the answer key, per-page and batch timing, final field/attachment checks, zero silent overwrites and zero auto-approvals. Use the release evidence template in [the tracker](TRACKER.md). Leave AWAITING-HUMAN when the remaining evidence needs someone at the machines. Release completion requires the real run.
