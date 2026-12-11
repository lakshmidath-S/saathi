# SAATHI

Privacy-first personal AI assistant for completing government paperwork and online administrative workflows under human control.

## Modular Architecture

```text
main.py                       Desktop application entrypoint (supports --headless-api)
Saathi.bat                    Double-click Windows desktop launcher (no terminal window)
workers.json                  Worker configuration (Reasoning + Vision machines)
saathi/
  desktop.py                  Native desktop shell (pywebview)
  models.py                   Shared task, worker, DOM, vault, and handoff schemas
  config.py                   Worker cluster configuration loader/saver
  vault/
    registry.py               13 predefined fields, alias resolution, custom-key validation
    store.py                  AES-256-GCM encrypted profile store + OS keyring adapters
    documents.py              Bounded in-memory session originals and batch identity
    pages.py                  PDF rendering (pypdfium2) and oriented image previews (Pillow)
    extraction.py             Vision candidate validation, provenance binding, uncertainty flags
    review.py                 Conflict grouping, partial review, and transactional merge
    provider.py               Live controller-owned VaultProvider implementation
    interface.py              VaultProvider protocol + test-only ReferenceVault stub
  workers/router.py           Ollama worker router (Reasoning + Vision document extraction)
  browser/dom_extractor.py    Frame-aware DOM perception & OTP/CAPTCHA/receipt detection
  browser/actions.py          Playwright action executor with local vault & memory-payload upload
  policy/engine.py            Deterministic approval, missing-info, missing-document, OTP, CAPTCHA & submit gates
  orchestrator/engine.py      Task loop, human handoff pause/resume, Master Stop & WebSocket stream
  sim_portal/routes.py        Built-in simulated Income Certificate portal (/sim-portal)
  api/server.py               REST + WebSocket control plane + SPA static serving
frontend/                     React 18 + Vite + Tailwind CSS outer interface
```

## Key Privacy & Safety Rules

- **Key-indirection vault:** Reasoning workers only see field key names and document roles (`full_name`, `income_proof`), never raw values. Substitution happens locally inside `saathi/browser/actions.py`.
- **3-machine topology (1 controller + 2 AI workers):** This machine runs the UI, Vault, Policy Engine, and Playwright; dedicated LAN machines handle `reasoning` (`qwen3:14b`) and `vision` (`qwen3-vl:8b` for document extraction and control-label fallback). Document extraction requests never fall back to the reasoning worker.
- **No silent overwrites or auto-approvals:** Extracted facts require explicit human confirmation in **Vault**. Already-saved fields are skipped during import and can only be changed through deliberate manual edits.
- **Deterministic policy gates:** Final submissions, legal declarations, sensitive fields, missing fields, missing/ambiguous attachments, OTP prompts, and CAPTCHAs always pause for explicit user handoff.
- **Master Stop:** Immediately cancels the running orchestrator task and halts browser execution.

## Worker Setup & Initial Model Fetch

Install Ollama on the worker machines and pull the configured models before running live extraction or reasoning tasks:

```sh
ollama pull qwen3:14b
ollama pull qwen3-vl:8b
```

Worker URLs in **Workers** are resolved by the controller. Use `http://127.0.0.1:11434` for Ollama on the same machine, or each worker's LAN address (`http://<worker-lan-ip>:11434`) for dedicated machines. Settings are saved in `workers.local.json`.

## Test the vault on a laptop

**Upload through the real Vault tab with OpenRouter Free.** From the Saathi root:

```sh
npm --prefix frontend run build
venv/bin/python -m tools.openrouter_vault_demo
```

Enter your OpenRouter API key at the hidden prompt, then enter a free vision model ID ending in `:free` that supports images and structured output. Press Enter to use `openrouter/free`. Open **http://127.0.0.1:8011**, select **Vault** and check for **OpenRouter Free · Laptop test** before choosing a synthetic PDF, JPEG or PNG. The demo sends each selected page to OpenRouter automatically and shows the resulting proposals for review. Confirmed values go into a temporary encrypted profile for this run. Ctrl+C ends the demo and discards that profile. In the lab, start the same checkout with `python main.py` (or `python main.py --headless-api`). Both regular launch modes use the configured Ollama vision worker, even when `OPENROUTER_API_KEY` is set. The two sessions have independent uploads and settings.

From the Saathi root with the project virtual environment active, run the following to exercise the built React app, FastAPI, review, encrypted storage, local form filling, attachments and controller restart. The test uses a temporary profile, a test key provider, the guided planner and deterministic vision responses. Install the project dependencies and Playwright Chromium as described below.

```sh
npm --prefix frontend run build
python -m unittest discover -s tests -p 'test_vault_e2e.py' -v
```

To measure a hosted vision model separately, use the optional smoke test. It generates one artificial page with two known answers, renders it through Saathi and scores the returned proposals with Saathi's validator. Run these commands individually:

```sh
python -m tools.openrouter_vault_smoke --dry-run
python -m tools.openrouter_vault_smoke --live
```

The dry run is offline. The live command prompts for a hidden OpenRouter API key in an interactive terminal or reads `OPENROUTER_API_KEY`. It sends one request to `openrouter/free`, which selects an available free model that accepts images and structured output. To pin a free model, pass its full ID ending in `:free`. Availability and free-tier rate limits vary. [OpenRouter free routing](https://openrouter.ai/openrouter/free) A pass reports two exact matches and zero extras, including preservation of a leading-zero PIN. The command accepts only its built-in fixture. The app's **Workers** settings remain the Ollama configuration for the lab. Hosted timings and scores belong in laptop evidence; V8.2 measures the actual lab system. [OpenRouter image input](https://openrouter.ai/collections/vision-models) · [Structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs)

## Encrypted Profile, Key Storage & Attachment Lifetime

- **Automatic encrypted profile (no vault password):** Saathi stores one AES-256-GCM encrypted JSON profile per OS user account (`schema_version`, `revision`, confirmed `fields`, and `approved_custom_keys`). Access relies on the signed-in OS user account.
  - **Linux:** `$XDG_DATA_HOME/saathi/profile.enc` (default `~/.local/share/saathi/profile.enc`), keyed via **Linux Secret Service** (`keyring` `SecretService.Keyring`).
  - **Windows:** `%LOCALAPPDATA%\Saathi\profile.enc`, keyed via **Windows Credential Manager** (`keyring` `WinVaultKeyring`).
  - Override the profile directory for isolated testing with `SAATHI_VAULT_DIR`.
- **Supported formats & starting limits:** PDF, JPEG, and PNG (`10` files/batch, `20 MiB`/file, `100 MiB` retained originals/session, `20` pages/PDF, `32 MP`/decoded image, `2,400 px` rendered long edge). Password-protected, corrupt and type-mismatched uploads report per-file errors. In the current build, selecting a file above the per-file size limit rejects the entire selection at registration. Remove that file and select the smaller files again. [Tracked under V2.1](docs/vault/TRACKER.md#laptop-verification)
- **Session attachment lifetime:** Selected originals stay in controller memory for form attachments until you remove them or restart Saathi. Restarting expires all session handles, drafts, and previews while reopening confirmed profile fields automatically. Your original files on disk are never modified or deleted.
- **Failure recovery:**
  - *Profile unavailable / missing OS keyring:* Unlock or start your OS keyring / Secret Service and click **Retry storage** in **Vault**. Saathi never silently replaces an existing profile's missing key.
  - *Vision worker offline or missing model:* Click **Check workers** or **Configure** in **Vault** to verify the host and model tag, then click **Retry failed pages** without repeating completed pages.
  - *Stale profile edit conflict:* Refresh the field value and retry saving.

## Running on Linux

From the repository root, use the Python environment that contains the Saathi dependencies. With the interface built, start the controller and open `http://127.0.0.1:8000` in your browser.

```sh
python main.py --headless-api
```

For a fresh Linux checkout with Python, Node.js, and npm installed:

```sh
python3 -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
(cd frontend && npm ci && npm run build)
```

After updating the React interface, rebuild it with `(cd frontend && npm run build)` and restart the controller. To launch the native window from a graphical Linux session, use `python main.py`.

## Running on Windows

```powershell
# 1. Install backend dependencies (inside venv)
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m playwright install chromium

# 2. Build frontend (or run `npm run dev` inside frontend/ for HMR)
cd frontend
npm install
npm run build
cd ..

# 3. Launch the Saathi Desktop Application
.\venv\Scripts\python.exe main.py
# (Or double-click Saathi.bat to launch with no console window)
```

## Demo Steps (Vault + Local Income Certificate Simulator)

1. Configure **Workers** (`reasoning`: `qwen3:14b`, `vision`: `qwen3-vl:8b`) and click **Save & Ping Workers**. For the three-machine release check, select **Ollama Workers** in the top bar before starting the form task. **Guided practice** uses a scripted browser planner. Verify an actual model request on each worker during the run. A successful ping measures connectivity only.
2. Open the **Vault** tab and use **Add documents** to select multiple synthetic PDF/JPEG/PNG files together.
3. Watch per-file progress, then review extracted candidates alongside their source document/page previews:
   - Choose between conflicting alternatives (no winner is preselected).
   - Correct ambiguous values, approve or dismiss proposed custom keys, and inspect any already-saved keys marked skipped.
   - Click **Confirm choices** to save only approved facts to the encrypted profile.
4. Assign document roles (`aadhaar_card`, `income_proof`) in **Documents for this session** (or pick/upload at handoff).
5. Select **Local income certificate demo** in **Target portal** and click **Apply for an income certificate** (or launch with `SAATHI_PORTAL_URL=/sim-portal`).
6. Approve sensitive fields, supply any missing one-off field (e.g., `purpose`), approve exact document attachments, enter demo OTP `482910`, confirm the legal declaration and final submit, and verify receipt `SAATHI-INC-2026-84721`.
7. Restart Saathi and open **Vault**: confirmed fields and approved custom keys reopen automatically, while **Documents for this session (0)** confirms old handles expired and your source files remain intact.

## Using the e-Filing Simulator

Saathi opens the [hosted e-Filing practice portal](https://saathi-pan-practice.adaptablejewel17.chatgpt.site/) by default. Choose **Verify PAN Status** to run the guided practice check (independent of the local vault workflow; requires internet access to the simulator).

## Automated Tests

Run from the Saathi root with its Python environment active. Build the frontend before the Python UI and end-to-end tests so they exercise the current bundle.

```sh
npm --prefix frontend run build
python -m unittest discover -s tests -p 'test_*.py' -v
node --test frontend/tests/*.test.js
```
