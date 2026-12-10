# Saathi setup

Recorded Thursday 10/12/2026 at 13:41 IST (UTC+05:30). Each review stamp covers the instructions, tables and commands in its section. Run shell commands from the repository root on the Linux controller. The commands below were checked against the source and are available for the operator's Linux verification.

## Start an existing installation

Reviewed Thursday 10/12/2026 at 13:41 IST.

Activate the Python environment that already runs Saathi. If it is named `venv`, the following launches the controller. Open [the local interface](http://127.0.0.1:8000) on the same machine.

```sh
. venv/bin/activate
python main.py --headless-api
```

After a frontend update, run `(cd frontend && npm run build)` and restart the controller. Finish or stop active tasks first. Tasks and the reference vault's field values live in the controller process.

## Install on a fresh Linux checkout

Reviewed Thursday 10/12/2026 at 13:43 IST.

If you need a copy of the committed project, clone its development branch, then compare your checkout with the [handoff baseline](AGENTS.md). Features recorded there as local changes require the corresponding working-tree files or a later commit containing them.

```sh
git clone --branch feat/saathi-desktop-interface https://github.com/lakshmidath-S/saathi.git
cd saathi
```

Use Python 3.11 or newer with `venv` support for the included test suite. Node.js 20 or newer with npm satisfies the Vite engine range in the frontend lockfile. The Playwright installer may request elevated privileges for Linux system libraries. Run the following in the Linux checkout before starting the controller.

```sh
python3 -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
(cd frontend && npm ci && npm run build)
python main.py --headless-api
```

FastAPI serves the built interface from `frontend/dist`. The API health endpoint returns `{"status":"ok","service":"saathi"}` when the controller is up. [Local health endpoint](http://127.0.0.1:8000/api/health)

## Connect the model workers

Reviewed Thursday 10/12/2026 at 13:41 IST.

For an existing cluster, keep the installed model tags and addresses. For a fresh worker, start Ollama on the intended machine and use `ollama pull MODEL` with the tag from [the generated worker table](#generated-repository-facts). Run `ollama list` on that machine to see the installed names.

Open **Configure** on the status bar. Set each enabled role's model tag and Ollama base URL, then use **Save & Ping Workers**. The controller resolves both addresses. Use the shipped URLs when Ollama runs on the controller, or enter the worker's reachable LAN hostname or IP when it runs on another Linux machine. A successful ping checks the Ollama tags endpoint. The live-worker regression below exercises actual inference.

The loader reads the repo-root `workers.local.json` before the tracked defaults. Saving through the interface writes that git-ignored override. If provisioning the file manually, include both roles because a local worker list replaces the shipped list. [Default workers](workers.json) · [Configuration loader](saathi/config.py)

## Choose a portal and execution mode

Reviewed Thursday 10/12/2026 at 13:41 IST.

Use **Target portal → Local income certificate demo** for local development. Choose **Ollama Workers** to exercise finish-line review, model planning and steering. **Guided practice** uses the deterministic workflow. The default hosted e-Filing practice portal requires internet access. Its guided **Verify PAN Status** journey uses the simulator's fictional record in either mode.

To make the local simulator the default for a launch, set the environment variable in that invocation. API clients can also select a target per task using the `start_url` field on `POST /api/tasks`. [Portal resolution](saathi/portals.py)

```sh
SAATHI_PORTAL_URL=/sim-portal python main.py --headless-api
```

## Develop the interface or open a desktop window

Reviewed Thursday 10/12/2026 at 13:41 IST.

For React hot reload, leave the headless controller running on port 8000 and run `(cd frontend && npm run dev)` in another terminal. Open the URL printed by Vite, normally `http://localhost:5173`. The development server proxies API, simulator and WebSocket traffic to the controller. [Vite config](frontend/vite.config.js)

For a native window on graphical Linux, run `python main.py` with the environment active and frontend built. The desktop shell starts its own backend on a free loopback port. On Windows the equivalent launcher is `venv\Scripts\python.exe main.py`. [Saathi.bat](Saathi.bat) uses the Windows virtual environment's `pythonw.exe`. [Desktop shell](saathi/desktop.py)

## Verify on Linux

Reviewed Thursday 10/12/2026 at 13:41 IST.

With the Python environment active and Playwright Chromium installed, run the Python suite and frontend state-stream tests. The paired cases use a scripted reasoning worker by default.

```sh
python -m unittest discover -s tests -v
node --test frontend/tests/task-stream.test.js
```

To evaluate the configured workers against the same local simulator, run the opt-in command below. The harness supplies the fictional handoff responses. Compare whether preparation stops at review, submission obtains one approved receipt, and a change to preparation during final approval prevents submission. Check the reported count of actions after the requested stopping point. [Paired regression](tests/test_paired_finish_lines.py)

```sh
SAATHI_PAIRED_WORKERS=1 python -m unittest discover -s tests -p test_paired_finish_lines.py -v
```

## Diagnose startup or connection problems

Reviewed Thursday 10/12/2026 at 13:41 IST.

| Symptom | First check |
| --- | --- |
| Health endpoint works but the main page returns 404 or shows an old interface | Build the frontend and restart the controller. It detects the distribution directory at backend import time. |
| Playwright reports a missing Chromium executable or shared library | Activate the controller's Python environment and rerun `python -m playwright install --with-deps chromium`. |
| A configured worker is offline | Verify its base URL from the controller and confirm Ollama is listening on that address. For a LAN worker, localhost points back to the controller. |
| Ping succeeds but inference reports a missing model | Match the configured tag to `ollama list` on the corresponding worker. |
| Task updates arrive but the live viewport cannot connect | Check WebSocket forwarding for `/ws/tasks/{id}/screen` as well as the task-state socket at `/ws/tasks/{id}`. The bundled Vite proxy forwards both. |

For project scope, development handoff and decision rationale, see [README](README.md), [agent handoff](AGENTS.md) and [decision history](decision.md).

## Keep documentation current

Reviewed Thursday 10/12/2026 at 18:43 IST.

Run this once per Git checkout after the automation files are available. A normal commit refreshes and stages the four generated Markdown sections based on the staged source. Existing Markdown prose outside those sections stays as written. The decision log also records the time and repository areas of staged code changes. Record the reason for design decisions in its dated manual entries.

```sh
python scripts/install_doc_hooks.py
```

On the first commit that introduces these files, include all four guides in the staged changes. Subsequent commits refresh their generated sections automatically. The hooks also refresh local Markdown after commits, merges, branch changes, and history rewrites. Unstaged source changes can leave corresponding unstaged documentation updates. A new clone needs its own hook installation.

For live updates while editing, run the watcher from the repository root. It polls local source every two seconds. Press **Ctrl+C** to stop it.

```sh
python scripts/sync_docs.py --watch
```

Use `python scripts/sync_docs.py` for a one-time worktree refresh or add `--check` to report stale generated content without writing. The scripts need Git and Python. They read repository files, exclude ignored local settings and vault data, and run independently of the Saathi app.

If your clone already has hooks or uses `core.hooksPath`, append `python scripts/sync_docs.py --staged` to the existing pre-commit and pre-merge-commit hooks. Use `python scripts/sync_docs.py` in the corresponding post hooks to refresh after Git changes.

## Generated repository facts

<!-- saathi-docs:start -->
*Refreshed Thursday 10/12/2026 at 18:58 IST.*

Source fingerprint · `4fb2effe21e1`

| Worker role | Shipped model | Ollama origin |
| --- | --- | --- |
| <code>reasoning</code> | <code>qwen3:14b</code> | <code>http://localhost:11434</code> |
| <code>vision</code> | <code>qwen3-vl:8b</code> | <code>http://localhost:11434</code> |

Python packages in `requirements.txt` · <code>fastapi</code>, <code>httpx</code>, <code>playwright</code>, <code>pydantic</code>, <code>python-multipart</code>, <code>pywebview</code>, <code>pywebview[qt]</code>, <code>uvicorn[standard]</code>.

Frontend scripts · <code>npm run build</code>, <code>npm run dev</code>, <code>npm run preview</code>.
<!-- saathi-docs:end -->
