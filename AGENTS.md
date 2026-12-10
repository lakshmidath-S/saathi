# Saathi contributor handoff

## Start with the working tree

*Recorded Thursday 10/12/2026 at 13:41 IST.*

The handoff baseline is branch `feat/saathi-desktop-interface`, commit `1fa069f` (“realtime viewport”), **plus local changes**. The commit contains live streaming and milestone planning. The working tree adds editable finish lines, mid-task steering, clarification, handoff highlighting, result cards, and the paired prepare/submit regression. Some files were untracked at handoff, including [TaskResult.jsx](frontend/src/components/TaskResult.jsx) and [the paired regression](tests/test_paired_finish_lines.py). A checkout of that commit alone omits those changes.

Run these read-only commands from the repository root to establish what is present in your copy before editing. If the branch has advanced, use its current diff and source for implementation details. Read [decision.md](decision.md) when you need the reason for a particular behavior.

```sh
git status --short --branch
git log -1 --oneline
git diff --stat
```

## Follow one task through the code

*Reviewed Thursday 10/12/2026 at 13:41 IST.*

| If you are changing… | Start here | What to preserve |
| --- | --- | --- |
| Goals, worker plans, corrections, or stopping | [TaskOrchestrator](saathi/orchestrator/engine.py), [WorkerRouter](saathi/workers/router.py), [shared schemas](saathi/models.py) | The controller opens the page, observes it, and requests review of the finish line before automated form actions. Steering increments the instruction version. Recheck it after inference or handoffs and before executing a proposal. An action already underway can finish. |
| Approval, form filling, or evidence | [policy](saathi/policy/engine.py), [page signals](saathi/browser/dom_extractor.py), [actions](saathi/browser/actions.py), [reference vault](saathi/vault/interface.py) | Match actions to current indexed controls. Resolve vault values on the controller. Vision labels ambiguous control crops. Draft completion requires an identifiable review page and submission requires a portal acknowledgment. |
| Live viewing, manual input, or stale UI updates | [API](saathi/api/server.py), [LiveView](saathi/browser/live_view.py), [screen client](frontend/src/screen-stream.js), [Task viewport](frontend/src/components/TaskViewport.jsx), [state client](frontend/src/api.js) | Task state uses a revisioned WebSocket. Screen frames use a separate binary WebSocket with viewer acknowledgments. Manual input uses the matching unresolved handoff ID and a 1200 × 820 viewport. Plan review and clarification are answered in chat. |
| Which portal or workflow runs | [portal selection](saathi/portals.py), [income certificate simulator](saathi/sim_portal/routes.py), [guided PAN flow](saathi/sim_portal/pan.py) | A new UI session starts in demo mode. Select **Ollama Workers** for model-driven tasks. A recognized PAN status goal on the hosted practice portal uses the guided flow even in worker mode. |
| User-visible plans and outcomes | [App](frontend/src/App.jsx), [chat and handoffs](frontend/src/components/ChatPanel.jsx), [workspace](frontend/src/components/LiveWorkspacePanel.jsx), [result card](frontend/src/components/TaskResult.jsx) | Preserve the distinction between reaching review, submitting with evidence, and seeing explicit approval. The local simulator closes the browser at task end. Its export is a text summary. |

## Verification still pending

*Recorded Thursday 10/12/2026 at 13:41 IST.*

The user runs the application on Linux and asked to run the tests there personally. The current finish-line and steering changes were reviewed by inspection. The latest frontend build, end-to-end outcomes, configured-worker behavior, and stream latency have no recorded Linux results here. Follow the user’s current instructions on verification. Installation, rebuild, and test commands are in [setup.md](setup.md).

For the next evaluation, use **Local income certificate demo**. The [paired harness](tests/test_paired_finish_lines.py) exercises three acceptance cases. “Prepare” should stop at review with zero receipt posts. “Submit” should require final approval, post exactly once, and retain the receipt reference. Changing “submit” to “prepare” during final approval should invalidate that approval and produce a draft. All three cases expect zero browser actions after their stopping point. The harness can use either a scripted worker or the configured Ollama workers. Record which one produced any reported result.

## Maintaining these records

*Recorded Thursday 10/12/2026 at 13:41 IST.*

Keep the [README](README.md) as the entry point, [setup.md](setup.md) for commands, and [decision.md](decision.md) for the dated rationale. For a changed section, record its review time. For a new decision, append its status, reason, evidence, and any decision it supersedes. Use the weekday and `DD/MM/YYYY at HH:MM IST` on each entry. If the decision time is unavailable, label a known commit or documentation time and identify which it is.

*Updated Thursday 10/12/2026 at 18:43 IST.*

Git hooks refresh the generated sections and record staged source changes in the decision log. Use `python scripts/sync_docs.py --check` to check freshness, and edit the surrounding prose for changes in behavior or reasoning. [Hook setup](setup.md#keep-documentation-current) · [Synchronizer](scripts/sync_docs.py)

## Generated repository facts

<!-- saathi-docs:start -->
*Refreshed Thursday 10/12/2026 at 18:58 IST.*

Source fingerprint · `4fb2effe21e1`

Routes declared on the app in `saathi/api/server.py`

- GET · <code>/api/health</code>, <code>/api/portals</code>, <code>/api/tasks/active</code>, <code>/api/tasks/{task_id}</code>, <code>/api/vault</code>, <code>/api/workers</code>
- POST · <code>/api/tasks</code>, <code>/api/tasks/{task_id}/handoff</code>, <code>/api/tasks/{task_id}/input</code>, <code>/api/tasks/{task_id}/messages</code>, <code>/api/tasks/{task_id}/stop</code>, <code>/api/workers/ping</code>
- PUT · <code>/api/vault/fields/{key}</code>, <code>/api/workers/{worker_id}</code>
- WEBSOCKET · <code>/ws/tasks/{task_id}</code>, <code>/ws/tasks/{task_id}/screen</code>

Regression files · <code>frontend/tests/task-stream.test.js</code>, <code>tests/test_live_view.py</code>, <code>tests/test_manual_input.py</code>, <code>tests/test_paired_finish_lines.py</code>, <code>tests/test_pan_practice.py</code>, <code>tests/test_reasoning_router.py</code>, <code>tests/test_task_completion.py</code>, <code>tests/test_vision_controls.py</code>.
<!-- saathi-docs:end -->
