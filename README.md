# SAATHI

Privacy-first personal AI assistant for completing government paperwork and online administrative workflows under human control.

## Modular Architecture

```text
main.py                       Desktop application entrypoint (supports --headless-api)
Saathi.bat                    Double-click Windows desktop launcher (no terminal window)
workers.json                  3-machine worker configuration (1 machine per model)
saathi/
  desktop.py                  Native Windows desktop shell (WebView2 via pywebview)
  models.py                   Shared task, worker, DOM, vault, and handoff schemas
  config.py                   Worker cluster configuration loader/saver
  vault/interface.py          VaultProvider contract + ReferenceVault stub
  workers/router.py           3-machine Ollama router (Reasoning, Vision, Document)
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
- **1 machine per model (3 workers):** Dedicated endpoints for `reasoning` (Machine 1), `vision` (Machine 2), and `document` (Machine 3), configurable from the UI.
- **Deterministic policy gates:** Final submissions, legal declarations, sensitive fields, missing fields, OTP prompts, and CAPTCHAs always pause for explicit user handoff.
- **Master Stop:** Immediately cancels the running orchestrator task and halts browser execution.

## Running Locally

```powershell
# 1. Install backend dependencies (inside venv)
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build frontend (or run `npm run dev` inside frontend/ for HMR)
cd frontend
npm install
npm run build
cd ..

# 3. Launch the Saathi Desktop Application
.\venv\Scripts\python.exe main.py
# (Or double-click Saathi.bat to launch with no console window)
```
