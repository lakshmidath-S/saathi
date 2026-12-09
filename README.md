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

## Running on Linux

From the repository root, use the Python environment that already contains the Saathi dependencies. With the interface built, start the controller and open `http://127.0.0.1:8000` in your browser.

```sh
python main.py --headless-api
```

For a fresh Linux checkout with Python, Node.js and npm installed, prepare the environment first.

```sh
python3 -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
(cd frontend && npm ci && npm run build)
```

After updating the React interface, rebuild it with `(cd frontend && npm run build)` and restart the controller. To launch the native window from a graphical Linux session, use `python main.py`.

The worker URLs in **Workers** are resolved by the Linux controller. Use `http://127.0.0.1:11434` for Ollama on that machine, or the worker’s LAN address for Ollama on another machine. Set the model name for each role to the name on its worker. Worker settings are saved in `workers.local.json`.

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

## Using the e-Filing simulator

**Task view** streams Chromium's viewport over a dedicated WebSocket while the browser is running. Navigation, scrolling and portal updates appear between agent actions. Each viewer acknowledges a decoded frame before receiving the newest one. If Chromium cannot start the screencast, connected viewers receive periodic stills. Completed tasks retain a final image.

In worker mode, the reasoning model creates a plan from the goal and the visible controls. Expand the plan in Task view to see the milestones. The worker can finish as soon as the portal shows the requested outcome. Vision helps identify ambiguous controls using small control images. A repeated action on the same page or repeated attempts without completing a milestone stop the workflow. The guided PAN simulator uses its built-in verification sequence.

During a handoff, **Task view** accepts clicks, scrolling and typing in the same browser session the agent was using. Click a field to focus it. Press **Esc** to return keyboard control to Saathi. After a CAPTCHA or login, use the handoff card to resume. For an OTP entered directly on the portal, choose **Continue from Task view**. The agent stays paused until you respond to the card.

Saathi opens the [hosted e-Filing practice portal](https://saathi-pan-practice.adaptablejewel17.chatgpt.site/) by default. **Browse portal** lets you use its services directly. **Go to** opens the homepage, PAN form, or full service directory. **Open in browser** provides a separate window.

Choose **Verify PAN Status** to start a guided task. Saathi opens a fresh browser session, fills the simulator’s fictional record and displays that session’s practice inbox in **Task view**. Enter its six-digit code in the chat handoff. The task completes when the portal shows **PAN is active.** This workflow runs locally in either execution mode and requires an internet connection to the simulator. Other simulation services can be used directly in **Browse portal**.

For a different destination, use **Target portal** to select the local income certificate demo or enter a custom URL. On Linux, launch with the local demo as the default using `SAATHI_PORTAL_URL=/sim-portal python main.py --headless-api`. In PowerShell, set the same variable before launching Saathi.

```powershell
$env:SAATHI_PORTAL_URL = "/sim-portal"
.\venv\Scripts\python.exe main.py
```

An API request to `POST /api/tasks` can still supply `start_url` for an individual task. The guided PAN workflow applies only to the hosted simulator.
