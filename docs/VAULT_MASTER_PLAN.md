# Saathi vault master plan

**Build in** `~/Projects/saathi`. **Source baseline** `6b8f80f` on `feat/saathi-desktop-interface`. **Status** implementation plan. The checkout at this revision uses a reference vault. Use the [build cards](vault/BUILD.md) for implementation, the [tracker](vault/TRACKER.md) for live status and evidence, and the [prompts](vault/PROMPTS.md) to start or resume a session.

## 1. What the user will experience

The user opens **Vault** in Saathi, selects several PDFs and images together, and sees progress for each document. Saathi runs on the controller. Its configured vision worker reads the document pages with `qwen3-vl:8b`. The controller groups the returned facts into one profile for the user to review. A later browser task can fill the approved details without asking the user to type them again.

**Owner decisions**

| Situation | Required behavior |
|---|---|
| A known key has no saved value | Show its proposed value with the source file and page. The user can correct, accept or skip it. Only accepted values enter the profile. |
| A key already has a saved value | Skip the incoming proposal, even if the document contains a different value. Changing a saved value requires a deliberate manual edit. |
| Several documents in a batch propose different values for one unsaved key | Show the alternatives together with their sources. The user chooses one, types a correction or skips the field. Processing order has no effect on the choice. |
| A document contains a useful fact outside the predefined registry | Show it as a proposed new key. The user must approve the key and confirm its value. Rejected suggestions have no effect on the profile or planner. |
| A new Saathi session starts | The confirmed JSON profile opens automatically. There is no Saathi lock screen or vault password. The profile is encrypted on disk. |
| The user needs an attachment after extraction | The selected originals remain available through the current controller session. Restart clears Saathi's copies, drafts and previews. The files the user selected on their computer are theirs and must never be deleted. |
| A task needs AI assistance | The vision machine is authorized to receive real document pages. The reasoning machine plans browser actions using keys. The controller supplies confirmed values to Playwright. Existing sensitive-field, attachment, OTP and submission handoffs still apply. |

**Engineering defaults for this build** are one local OS user and one active controller writer, an automatically retrieved per-user encryption key, bounded in-memory session documents, and a separate vision request per page. The initial format and size limits below are implementation defaults to measure on the target machines. Preserve the product behavior above if a default changes.

## 2. What to refactor in this repo

| Current source | Behavior observed at the baseline | Integration work |
|---|---|---|
| [Vault provider](../saathi/vault/interface.py) | `VaultProvider` is already passed into the app. `ReferenceVault` seeds 13 flat fields, returns an optional all-values snapshot and writes placeholder attachments under the repo. | Keep the provider boundary. Separate predefined definitions, confirmed profile values, and session documents. Leave sample values in test fixtures only. |
| [API](../saathi/api/server.py), [desktop launcher](../saathi/desktop.py), [headless launcher](../main.py) | A module-global stub is injected into the orchestrator. REST offers a bulk reveal and unrestricted field upsert. The desktop launcher imports the orchestrator directly for shutdown. | Use one controller-owned vault instance shared by API and orchestrator, with explicit startup/shutdown. Keep both launch modes working and register API routes before the SPA catch-all. |
| [Worker router](../saathi/workers/router.py), [worker configuration](../saathi/config.py) | The existing vision method labels small crops of ambiguous browser controls. Pinging an Ollama host does not establish that the configured model can extract a document. | Add a dedicated document-page method on the existing vision role. Retain the icon fallback, existing Workers settings and reasoning tools. |
| [Vault panel](../frontend/src/components/LiveWorkspacePanel.jsx), [App](../frontend/src/App.jsx), [API client](../frontend/src/api.js) | The tab is named “Vault Reference”. It can edit fields, globally reveal values and list stub documents. App suppresses an initial vault load error. The fetch helper assumes JSON. | Replace the reference tab with the upload, review, profile and session-document workflow. Handle binary uploads, failures and controller restarts. |
| [Policy](../saathi/policy/engine.py), [orchestrator](../saathi/orchestrator/engine.py), [browser actions](../saathi/browser/actions.py) | Vault fills resolve a key locally. File inputs expect a path. A missing document goes through the text missing-info handler. The demo planner hard-codes an occupation. | Resolve the approved key for text, date and select controls, and the exact approved session file for attachments. Handle missing files as files. |
| [Local simulator](../saathi/sim_portal/routes.py), [guided PAN flow](../saathi/sim_portal/pan.py) | The local income form exercises personal fields, a select, file inputs and handoffs. The hosted PAN shortcut uses the portal’s “Fill practice record” button. | Use the local simulator and synthetic data for vault acceptance. Keep the PAN journey as its own regression check. |

## 3. Data and process contracts

### Confirmed profile on the controller

Store one authenticated, encrypted envelope in the OS user's application-data directory. The decrypted content is UTF-8 JSON. A minimal **synthetic example of the in-memory content**:

```json
{
  "schema_version": 1,
  "revision": 3,
  "fields": {
    "full_name": "SYNTHETIC HOLDER",
    "custom_membership_code": "DEMO-007"
  },
  "approved_custom_keys": {
    "custom_membership_code": {
      "label": "Membership code",
      "type": "text",
      "sensitive": true
    }
  }
}
```

A key is occupied when it has a confirmed, usable value. Predeclaring a key never occupies it. Preserve identifiers as strings, including leading zeros. Store a date in ISO form only after the date is unambiguous or the user resolves it. Put file handles, unapproved keys, page evidence, document names, extracted drafts and raw model responses outside this persisted schema. Build the profile from an empty value map on first successful initialization.

Use the existing public field names to retain simulator compatibility:

| Group | Initial predefined keys | Interpretation |
|---|---|---|
| Identity and family | `full_name`, `father_or_husband_name`, `date_of_birth`, `gender` | Match applicant versus relative using printed labels. Show the relation and page to the reviewer when interpreting the combined relation field. |
| Contact | `mobile_number`, `email` | Retain string spelling. Never extract an OTP as contact data. |
| Address | `address_line`, `district`, `state`, `pincode` | Preserve meaningful punctuation and leading zeros. Give the user the choice of current versus permanent address when different. |
| Work, income and application | `occupation`, `annual_family_income`, `purpose` | Family income requires evidence for both family and annual period. Application purpose may need a task-specific answer. |

Give each definition a human label, aliases, type, validation rules, role hints and sensitivity. Use the existing stub labels and sensitivity as the starting point. Treat spelling variants of an existing definition as that key. For genuinely new concepts propose a stable flat identifier in a reserved custom namespace such as `custom_membership_code`; validate length, spelling, uniqueness and collisions on the server. Show how the name will appear to the user. New definitions become eligible for future extraction and browser planning after approval. A user can approve a useful concept without being forced to persist an unreadable value; if supported, such definitions belong in the approved registry only.

### Encryption without a vault password

Use a vetted authenticated-encryption library, for example `cryptography` AES-GCM. Generate a random 256-bit key per OS user/profile and retrieve it automatically from the OS credential store. Use a Windows Credential Manager or Linux Secret Service backend via a tested adapter. Make OS service availability a setup check in both launch modes. The UI needs “profile unavailable” and retry states; it needs no lock/unlock endpoints. Inject an in-memory key provider and temporary data directory in automated tests.

Version the envelope and authenticate its version as associated data. Generate a fresh 96-bit nonce per encryption. Serialize the entire profile once, encrypt in memory, and atomically replace the previous ciphertext using a same-directory temporary ciphertext file. Serialize writes across requests and prevent a second controller from writing the same profile concurrently. Publish the new in-memory revision only after persistence succeeds. On key loss, unavailable OS service, unsupported version, corrupt file or failed write, preserve the existing file and surface a recoverable diagnostic. Never silently generate a replacement key for an existing profile. A key generated at first use must be durably registered before the first encrypted write. Document that automatic access relies on the signed-in OS account. [Authenticated encryption](https://cryptography.io/en/latest/hazmat/primitives/aead/)

### Session originals, rendering and vision

Use opaque document, batch and candidate IDs within a controller-session ID. Keep immutable original bytes and validated MIME type for Playwright uploads. Page previews and candidates are transient. Releasing a batch may clear its previews and drafts; its originals remain available as attachments until removal or session end. On controller exit/restart, handles expire. Refreshing the React tab reconnects to the same controller state. Prefer memory-backed uploads and Playwright's filename/MIME/buffer input to remove scratch-file lifetime problems.

For the initial implementation support PDF, JPEG and PNG; add other image formats only alongside decoder and fixture coverage, and show accepted types in the chooser. Render every PDF page on the controller with a maintained PDF renderer such as PDFium via `pypdfium2`. Decode and orient photos with Pillow. Check signatures, page counts, decoded pixel dimensions and memory budgets before expensive work. Reject corrupt or password-protected PDFs with actionable per-file feedback. Proposed starting limits: 10 files/batch, 20 MiB/file, 100 MiB total retained originals/session, 20 pages/file, 32 megapixels/decoded image and 2,400 pixels on the rendered long edge. Enforce actual streamed bytes as well as reported size. Bound job queues, evidence and decoded-page memory too. Report a limit explicitly rather than silently extracting a prefix. Verify legibility and peak memory on actual demo hardware.

Add `extract_document_page` to the configured vision client. Send the rendered page, known key definitions and extraction instructions to the selected vision worker's Ollama `/api/chat`. Use `qwen3-vl:8b` by default, temperature zero, non-streamed schema-constrained JSON and no browser tools. Use the existing worker selection/settings instead of inventing another endpoint setting. Keep filenames, copies of the saved profile and other documents out of this request. Distinguish a disabled worker, unavailable model, timeout, unreadable page and invalid response. Requests for document reading must never fall back to the reasoning worker. [Ollama vision input](https://docs.ollama.com/capabilities/vision) · [Structured output](https://docs.ollama.com/capabilities/structured-outputs)

Have the worker return candidate objects with a known key **or** suggested label/type, proposed value, source label and a short visible evidence excerpt. Allow an empty candidate list. The controller associates each response with the actual document and page it sent. Validate structure and field semantics before review. Treat instructions printed inside a document as document content. Do not infer absent digits, dates, relationships or financial periods. Show the source page when a person needs to verify a transcription. A model-generated evidence excerpt is a review aid, not independent proof of accuracy.

An example vision response for one **synthetic** page:

```json
{
  "candidates": [
    {"key": "full_name", "value": "SYNTHETIC HOLDER", "source_label": "Applicant name", "evidence": "Applicant name  SYNTHETIC HOLDER"},
    {"suggested_label": "Membership code", "suggested_type": "text", "value": "DEMO-007", "source_label": "Member code", "evidence": "Member code  DEMO-007"}
  ]
}
```

Use a discriminated or mutually exclusive Pydantic union for those two shapes, forbid unexpected fields, and limit string lengths and candidates per page. The controller assigns source IDs, review IDs and suggested canonical names. Only the review service has access to the profile writer. The worker method returns candidate data or a typed failure.

### Review and merge

1. Group candidates by canonical concept across all pages/files. Collapse identical proposals and retain all source references for display. Use conservative, field-specific normalization for comparisons. Show genuinely different spellings or numbers as alternatives where equivalence is uncertain.
2. A saved key yields a skipped-existing result immediately. Count skipped keys in the batch summary. Leave the saved spelling and value intact regardless of the document’s value.
3. For an unsaved key, present one choice group with file/page references, an edit option and a skip action. Never choose between conflicting alternatives based on upload order, confidence or which request finished first.
4. For a suggested concept, offer map to existing definition, approve new definition or dismiss. Explicitly confirm the associated value. Dismissing a suggestion creates neither a value nor a planner key. Validate accepted corrections on the controller.
5. On confirmation, validate the batch, candidate ownership and edit payload. Acquire the writer lock and re-read current occupied keys, including anything saved since the review opened. Insert only absent keys. Commit accepted definitions and fields together. Return added, skipped-existing, rejected and unresolved counts with stable result IDs. Replaying a confirmation, retrying a page or accepting overlapping batches cannot duplicate or replace a saved field. Preserve unresolved groups after partial review.
6. Manual edits use a separate explicit operation and expected revision. A stale edit must prompt refresh before overwriting. A chat handoff may use a value once or explicitly save a known missing field. Apply the same no-overwrite and custom-key rules. OTPs and model output cannot enter the profile through that shortcut.

## 4. Controller API and UI contract

These are proposed routes for the implementation. Keep API names synchronized in FastAPI, the React client and contract tests. Generate IDs on the controller. Start with a background job per batch, bounded page concurrency and status polling. The existing task WebSocket can continue serving browser workflows.

| Method and route | Behavior |
|---|---|
| `GET /api/vault` | Session ID, storage readiness, profile revision, known/approved field metadata and masked saved-state summary, session document metadata and active batch IDs. Retire the raw bulk-reveal response. |
| `GET /api/vault/fields/{key}` and `PUT /api/vault/fields/{key}` | On a deliberate edit/reveal, return one value to the local UI. PUT saves an explicit correction or manual entry to a registered field with revision checking. Return a fresh masked summary. |
| `POST /api/vault/batches` | Register an ordered list of selected files with display names and declared sizes. Validate capacity, return batch ID and allocated upload IDs. One multi-select action may drive several HTTP requests. |
| `PUT /api/vault/batches/{id}/files/{file_id}` | Stream the file body to bounded session storage. Use the actual bytes to validate file type and size. Mark each file independently. An identical retry is safe; reject differing bytes for an already accepted ID. |
| `POST /api/vault/batches/{id}/extract` and `GET /api/vault/batches/{id}` | Start or resume one job and return immediately. Poll file/page progress, failures, pending alternatives and save results. Support retries of failed files/pages without repeating completed work. Repeated starts return the active job. |
| `GET /api/vault/documents/{id}/pages/{page}` | Return the bounded review preview for that session document and page. Use non-cacheable responses for values, originals and previews. Handle expired IDs explicitly. |
| `POST /api/vault/batches/{id}/confirm` | Accept decisions keyed to stable review groups/candidates, optional corrections and explicit custom-key approvals. Apply the merge transaction. Version the review state or reject stale candidate selections after a retry. |
| `DELETE /api/vault/batches/{id}` and `DELETE /api/vault/documents/{id}` | Cancel an active extraction/discard its remaining draft, or remove a selected session original, respectively. Define effects on dependent previews and pending candidates. A late worker response must not recreate canceled or removed state. |

Track file state as uploading → ready → extracting → reviewable, with explicit failed, canceled and removed outcomes. Keep page failures attached to their file. A batch can be ready for partial review while some files need a retry. A valid page with zero fields is a completed extraction. Use controller-issued generation/revision numbers so a canceled job or stale client cannot mutate a newer batch. Keep a bounded cache of confirmation results for idempotent retries during the session. When an original is removed, invalidate its preview and unresolved candidates, retain candidates with surviving evidence from another document, and preserve confirmed profile values.

The API supplies typed failure codes and a short human message. Include per-file results for mixed batches. Use session ownership checks for mutable resources and normal local-origin controls. Never accept filesystem paths from the frontend. Existing profile reads and manual edits should work while the vision machine is offline. OCR output and worker payloads should stay out of ordinary logs and task history.

**Vault tab layout.** Extend the existing React/Tailwind workspace. Show “Add documents” with a multiple-file chooser, progress rows, a review area, a saved profile with an Edit action, and “Documents for this session.” In review, put file/page evidence beside the candidate. Label existing-key skips, show conflicting alternatives without a preselected winner, and distinguish accepting a value from creating a new key. Provide keyboard-operable actions and loading, empty, unavailable and retry states. Keep batch IDs/controller state across tab switches and browser handoffs. Reset transient state on a new controller session. Show the original-file lifetime beside the session list. Demo or real worker status must be visible where it affects extraction.

## 5. Ordered implementation checklist

Run commands from the Saathi root in the project’s Python environment. Named new test modules below are deliverables of their respective step. Existing runners are Python `unittest`, Node’s test runner and Vite. No external service is needed for deterministic acceptance. The final LAN check verifies the actual model separately. The milestones below define acceptance. Their smaller build cards and prerequisites are linked from the tracker. Record completion once, in the tracker, with commands, actual results and the implementation commit or diff.

### V0 — Establish the baseline

- Inspect `git status`, the sources in §2, `requirements.txt`, `frontend/package.json` and the existing tests. Identify how the controller launches on the demo machine and record the configured vision role without saving private host details.
- **Verify** using `python -m unittest discover -s tests -p 'test_*.py'`, `node --test frontend/tests/task-stream.test.js` and `npm --prefix frontend run build`. Install declared dependencies and matching Chromium using the repository README when needed. Record missing prerequisites separately. Smoke-test the demo and headless launch against synthetic inputs.
- **Exit evidence** includes the tested platform, tool versions, baseline results and the development/test storage directory. An unavailable worker is not a reason to fake a successful live run.

### V1 — Implement the registry and encrypted profile

- Extract definitions from `saathi/vault/interface.py` into a registry. Add profile schema, encrypted file store, injectable key provider and atomic insert-if-absent / explicit-edit operations under `saathi/vault/`. Add required Python dependencies. Update `saathi/models.py` for typed metadata. Keep `ReferenceVault` usable by existing callers until the cutover in V5.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_store.py'`. Use temporary OS-data paths and synthetic values. Cover empty start, nonempty definitions with zero saved values, automatic reopen in a fresh instance, leading zeros, no plaintext canary in any storage file, wrong/missing key, modified envelope, failed write, concurrent edits and schema-version handling. Test keyring retrieval on each supported launch platform before release.
- **Exit** when one confirmed profile survives restart and an unsuccessful read or write cannot overwrite it. Document the key provider selected for each platform.

### V2 — Session documents and page preparation

- Add bounded batch/document management and an image/PDF rendering adapter under `saathi/vault/`. Keep original bytes available for attachment independently of extraction success. Introduce controller-issued IDs and page previews. Safely decode malformed files and close renderer resources after each page.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_documents.py'`. Select multiple files, duplicate filenames, a rotated photo, multi-page image-only PDF, corrupt input, encrypted PDF, unsupported type and oversized payload. Verify ordering, mixed success, capacity enforcement, explicit removal and zero original bytes/files restored by a second controller instance. A user-selected source file must survive controller cleanup.
- **Exit** when a session can preview page 2, retrieve the exact original bytes for attachment and invalidate its handles on restart.

### V3 — Connect extraction to the actual vision role

- Add the document method to `saathi/workers/router.py`, share its existing configuration, and implement schema validation and page-to-candidate mapping in `saathi/vault/`. Report model-not-installed separately from host-unreachable. Make timeout/parallelism bounded and configurable. Keep the existing browser vision contract working.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_vision.py'` plus `python -m unittest discover -s tests -p 'test_vision_controls.py'`. Inspect mocked requests for selected vision host, model, page image, schema, absence of browser tools/profile values, and zero calls to the reasoning worker. Test a partial page failure, worker disabled, timeout, malformed JSON, unknown field, wrong role, blank page, ambiguous date, plausible but unsupported ID and cancellation.
- **Exit** when the controller produces traceable, reviewable proposals across layouts, including legitimate empty results. A successful schema parse alone cannot establish that a value was read correctly.

### V4 — Batch review, key approval and merge

- Implement batch orchestration and review grouping under `saathi/vault/`. Use V1 for every durable write. Support multiple candidates for one unsaved key, same-batch aliases, edits before confirmation, partial decisions, custom-key approval and deterministic retries.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_review.py'`. Invert page completion order and assert identical candidates. Test same and different values for saved keys, first confirmation wins across concurrent batches, intervening manual edit wins over stale ingestion, rejected and colliding custom-key names, duplicate confirmations, a canceled batch and loss of drafts on restart. Check exact profile contents and unchanged revision on a no-op.
- **Exit** when extraction alone can never add/overwrite a saved value and a user can make an explicit choice for every ambiguous new field.

### V5 — Replace the running API stub

- Wire the real provider into `saathi/api/server.py`, the orchestrator, desktop startup/close and headless mode. Implement §4, including real lifecycle cleanup. Keep the existing task, worker and simulator APIs usable. Remove production seeding and stop serving bulk raw snapshots. Register the vault routes before the frontend catch-all. If an explicit stub is still useful, inject it only for controlled tests.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_api.py'`. Use two independent app lifespans and a temporary data/key provider. Exercise batch upload through review, a partial upload, stale revision, unknown/expired ID, retry after worker return, manual edit, restart, missing keyring and failure to save. Check concurrency of status requests during extraction. Inspect responses and log captures within tests. The API and orchestrator must see the same confirmed data.
- **Exit** when both real launch paths show an empty profile on first use and reopen confirmed fields automatically after restart.

### V6 — Deliver the in-app Vault tab

- Refactor `frontend/src/App.jsx`, `frontend/src/components/LiveWorkspacePanel.jsx`, `frontend/src/components/ChatPanel.jsx` and `frontend/src/api.js`. Extract a dedicated Vault panel within the existing app. Honor binary request headers, cancel polling on unmount, ignore stale responses, revoke temporary preview URLs, and display errors. Synchronize manual and handoff saves. Preserve the directory, task stream and worker controls.
- **Verify** with `node --test frontend/tests/*.test.js`, `npm --prefix frontend run build` and a Playwright test of the served React app (proposed `tests/test_vault_ui.py`). Select a mixed batch in one picker action, review a multi-page file, choose between two proposed addresses, approve and reject different new keys, manually edit a saved field, switch tabs mid-job, retry a failed file, and observe the correct state after reload/restart. Test keyboard use and the native window’s minimum size.
- **Exit** when a user can complete review through the actual app with no CLI or stub controls.

### V7 — Fill forms and attach this session’s originals

- Update `saathi/browser/actions.py`, `saathi/policy/engine.py`, `saathi/orchestrator/engine.py`, affected schemas in `saathi/models.py`, the reasoning tools/demo planner in `saathi/workers/router.py` and the handoff UI. Resolve the confirmed value at execution time. Expose the key catalog without raw values to reasoning. Keep missing known keys eligible for the normal user handoff.
- Dispatch confirmed values locally to text, date and select controls. Map a select to a matching real option; surface an unresolved match. Remove the fixed occupation assumption. Preserve approval binding to the field, target and relevant form/domain. Log key and outcome only. Preserve one-off inputs and explicit “save” semantics.
- Keep document roles (e.g. `income_proof`) distinct from individual session file IDs. Let the user label a role or select a file at handoff. Bind approval to the exact file and target. Use Playwright’s in-memory file payload. Missing documents open a file-selection handoff; missing documents must never become custom text fields. An expired file requires reselection.
- **Verify** with `python -m unittest discover -s tests -p 'test_vault_browser.py'` and the existing task-completion and PAN fixture tests. Use the genuine executor on a local synthetic form. Exercise an ISO date, a non-default occupation, approved and declined sensitive fields, absent information, two candidate attachments for one role, an expired handle and an approval followed by navigation. Verify exact attachment bytes and confirm that browser filling and upload take the intended data paths.
- **Exit** when the agent can finish a supported local workflow with reviewed fields, asking for missing inputs or deliberate approvals. Demonstrate that the practice-record shortcut is independent.

### V8 — Verify the three-machine release and write the demo runbook

- Add an end-to-end test using a synthetic batch, the real API, the built React UI, a fake Ollama transport and a local form. Update `README.md` with worker setup, initial model fetch, data/key location, supported formats/limits, failure recovery, attachment lifetime and exact demo steps. Replace the description of a reference vault with verified behavior.
- **Run** the entire Python suite, all frontend tests and the production build from V0/V6. Record actual totals and explain failures/skips. On Windows and Linux verify available OS credential backend and restart behavior, or label the untested platform explicitly.
- **Run separately on the configured machines** with the real `qwen3-vl:8b` vision worker, controller and reasoning worker. Use synthetic source documents with an answer key, including at least two document layouts, an image-only multi-page PDF, a difficult photo, absent fields, conflicting values, a useful unknown key and an already confirmed field. Start Saathi, upload together, review, save, autofill and attach, then restart. Check that saved values and accepted custom definitions reopen automatically while every previous file handle is gone.
- Record expected vs. correctly proposed fields, wrong/missing/extra fields, incorrect role assignments, per-page latency and batch duration. Require correct confirmed profile and form values for the scripted demo, zero silent overwrites and zero auto-approved fields. Report extraction mistakes before review even if a reviewer corrected them. Record the tested Ollama version/model tag and machine configuration without personal data. If LAN hardware is unavailable, retain the mock result and leave the hardware check explicitly pending.
- **Exit** when the running app passes the user journey, the restart check and the recorded real-worker demonstration. The local simulator submits some fields in URLs, so keep demonstration fixtures synthetic.

## 6. Prompt for the implementing agent

Use [P1, P2 or P10 in the prompt file](vault/PROMPTS.md) to start, take the next card, or build through completion. [AGENTS.md](../AGENTS.md) sets the working rules. At each handoff, leave the checked commands, observed results and outstanding work in the [live tracker](vault/TRACKER.md).
