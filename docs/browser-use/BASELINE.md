# BASELINE — Saathi × browser-use (T0.1)

**Date:** 2026-12-11
**Task:** `T0.1` — Re-verify evidence and measure the baseline

## 1. Environment

| Item | Observed value |
|---|---|
| OS | Fedora Linux 45 (KDE Plasma Desktop Edition), kernel `7.3.4-300.fc45.x86_64` (`x86_64`) |
| Python (project `venv`) | `Python 3.15.2` (`/home/muzammilck/Projects/saathi/venv`) |
| Node / npm | `v22.23.1` / `10.9.8` |
| Git branch | `feat/browser-use` (other local branches: `feat/saathi-desktop-interface`, `feat/vault`, `main`) |
| `git log -1` | `6b8f80fcbe639631808893c00f9d0088b996fe65` (`fallback`, `LordorWhat <lakshmidath.s@gmail.com>`, `2026-12-09 15:27:46 +0530`) |
| `requirements-browser-use.txt` | `browser-use==1.0.12` (`requirements.txt` unchanged) |
| Installed `browser-use` | `1.0.12` in `/home/muzammilck/Projects/saathi/venv/lib/python3.15/site-packages` (`pip check`: no broken requirements) |
| Playwright Chromium | Already installed at `/home/muzammilck/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome` |
| `pytest` in `venv` | Not installed (`No module named pytest`); tests run via stdlib `unittest` |

## 2. Commit comparison vs `6fb2df1`

`HEAD` (`6b8f80f`, "fallback") is 1 commit ahead of `6fb2df1` ("Toolcall issue", the original ledger baseline).

`git diff --stat 6fb2df1..HEAD -- frontend/ saathi/orchestrator/ saathi/browser/ saathi/workers/ saathi/models.py saathi/api/`:

```text
 frontend/src/App.jsx                  |  46 ++++++----
 frontend/src/api.js                   |  86 ++++++++++++++---
 frontend/src/components/ChatPanel.jsx |   2 +-
 frontend/tests/task-stream.test.js    |  42 +++++++++
 saathi/api/server.py                  |   9 +-
 saathi/browser/dom_extractor.py       | 127 +++++++++++++++++++++++---
 saathi/models.py                      |   3 +
 saathi/orchestrator/engine.py         | 167 +++++++++++++++++++++++++---------
 saathi/workers/router.py              |  63 +++++++++++--
 9 files changed, 451 insertions(+), 94 deletions(-)
```

(Full `git diff --stat 6fb2df1..HEAD` additionally includes `README.md`, `tests/test_task_completion.py`, and `tests/test_vision_controls.py` — 12 files, 608 insertions, 97 deletions.)

## 3. `verify_evidence.py` result

Command: `python docs/browser-use/verify_evidence.py --saathi-root .`

- **Result:** `32 ok/skipped, 0 FAILED` (0 FAIL rows).
- **Pre-reconciliation note:** Prior to updating `EVIDENCE.md` and `verify_evidence.py` from `6fb2df1` to `6b8f80f` (and fixing `B-03`/`B-07a`/`B-07b`), `S-01`, `S-06`, and `S-16` failed.

## 4. Existing test baseline

| Suite | Command | Passed | Failed | Skipped | Duration |
|---|---|---|---|---|---|
| Python (`tests/`) | `python -m unittest discover -s tests -v` | 8 | 0 | 0 | 12.060s |
| Frontend (`frontend/tests/`) | `node --test frontend/tests/task-stream.test.js` | 2 | 0 | 0 | 409.75ms |
| **Total** | | **10** | **0** | **0** | |

Python test breakdown:
- `tests/test_pan_practice.py` (`PanPracticeTests`, `PortalTargetTests`): 4/4 passed (uses local `pan_fixture.html`, offline; real Chromium launched).
- `tests/test_task_completion.py` (`TaskCompletionTests`): 2/2 passed.
- `tests/test_vision_controls.py` (`ControlCropTests`, `VisionRouterTests`): 2/2 passed (launches Chromium for frame crop test).

## 5. Open human-gate items (`DECISIONS.md` §E)

- `OQ-4` (branch): confirmed `feat/browser-use` (merge reviewer still open).
- `OQ-1` (spike/demo LLM): `qwen3:14b` via LAN Ollama on Machine 1 (`http://<MACHINE_1_IP>:11434/v1`; Machine 2 runs `qwen3-vl:8b`); Machine 1 IP / reachability from laptop and whether to also run a hosted model in P-3 remain open.
- `OQ-2` (VM/container for autonomous runs): **still open** (blocks `T1.1`).
