# SAATHI

Privacy-first personal AI assistant for completing government paperwork and online administrative workflows under human control.

## Modular Architecture

```text
main.py                       Desktop application entrypoint (supports --headless-api)
Saathi.bat                    Double-click Windows desktop launcher (no terminal window)
workers.json                  Worker configuration (Reasoning + Vision machines)
saathi/
  desktop.py                  Native Windows desktop shell (WebView2 via pywebview)
  models.py                   Shared task, worker, DOM, vault, and handoff schemas
  config.py                   Worker cluster configuration loader/saver
  vault/interface.py          VaultProvider contract + ReferenceVault stub
  workers/router.py           Ollama worker router (Reasoning + Vision)
  browser/dom_extractor.py    Frame-aware DOM perception & OTP/CAPTCHA/receipt detection
  browser/actions.py          Playwright action executor with local vault resolution
  policy/engine.py            Deterministic approval, missing-info, OTP, CAPTCHA & submit gates
  orchestrator/engine.py      Task loop, human handoff pause/resume, Master Stop & WebSocket stream
  sim_portal/routes.py        Built-in simulated Income Certificate portal (/sim-portal)
  api/server.py               REST + WebSocket control plane + SPA static serving
frontend/                     React 18 + Vite + Tailwind CSS outer interface
```

## Key Privacy & Safety Rules

- **Key-indirection vault:** Inference workers only see field/document key names (`full_name`, `aadhaar_card`), never raw values. Substitution happens locally inside `saathi/browser/actions.py`.
- **3-machine topology (1 controller + 2 AI workers):** This machine runs the UI, Vault, Policy Engine, and Playwright; dedicated LAN machines handle `reasoning` (`qwen3:14b`) and `vision` (`qwen3-vl:8b`, used for UI fallback and document scan extraction on upload).
- **Deterministic policy gates:** Final submissions, legal declarations, sensitive fields, missing fields, OTP prompts, and CAPTCHAs always pause for explicit user handoff.
- **Master Stop:** Immediately cancels the running orchestrator task and halts browser execution.

## Running Locally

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

## Using the e-Filing simulator

Saathi opens the [hosted e-Filing practice portal](https://saathi-pan-practice.adaptablejewel17.chatgpt.site/) by default. **Browse portal** lets you use its services directly. **Go to** opens the homepage, PAN form, or full service directory. **Open in browser** provides a separate window.

Choose **Verify PAN Status** to start a guided task. Saathi opens a fresh browser session, fills the simulator’s fictional record and displays that session’s practice inbox in **Task view**. Enter its six-digit code in the chat handoff. The task completes when the portal shows **PAN is active.** This workflow runs locally in either execution mode and requires an internet connection to the simulator. Other simulation services can be used directly in **Browse portal**.

For a different destination, use **Target portal** to select the local income certificate demo or enter a custom URL. To change the startup default, set the environment variable before launching Saathi. For example, in PowerShell:

```powershell
$env:SAATHI_PORTAL_URL = "/sim-portal"
.\venv\Scripts\python.exe main.py
```

An API request to `POST /api/tasks` can still supply `start_url` for an individual task. The guided PAN workflow applies only to the hosted simulator.
