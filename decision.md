# Saathi decision log

**Recorded Thursday 10/12/2026 at 13:41 IST.** Times use Indian Standard Time (UTC+05:30) and day/month/year. “Commit” gives the Git author time, rounded down to the minute. “Recorded” gives the documentation time for decisions whose original conversation time is unavailable. The working-tree entries describe changes present in this checkout at recording time. To inspect a historical entry, run `git show <hash>`.

## Architecture and portal selection

| Time and source | Decision | Why it matters |
| --- | --- | --- |
| Commit Tuesday 08/12/2026 at 16:43 IST · `17e3d67` | The controller owns the Playwright session, local vault, policy checks, task state and UI. Workers propose actions. A local executor resolves vault keys when filling fields or uploading documents. | Personal values can stay with the controller while models select fields. Policy can pause sensitive operations, declarations and final submission. The reference vault supplies fictional data for development. [Vault contract](saathi/vault/interface.py) · [Policy](saathi/policy/engine.py) |
| Commit Tuesday 08/12/2026 at 16:43 IST · `17e3d67` | Offer a native desktop window and a loopback API serving the built React interface. Keep worker endpoints and model tags configurable with a local override. | The same controller can run interactively or from a Linux terminal, and each installation can point the roles at its own model machines. [Entrypoint](main.py) · [Configuration loader](saathi/config.py) |
| Commit Tuesday 08/12/2026 at 16:43 IST · `17e3d67` | Keep a deterministic UI demo and a local income-certificate portal alongside model-driven execution. Provide Master Stop and one active task. | A repeatable multi-page form exercises handoffs and receipt handling without filing a real application. One active browser task gives Stop a clear target. |
| Commit Wednesday 09/12/2026 at 09:27 IST · `d0afa56` | Default to the hosted e-Filing practice portal. Give **Verify PAN Status** a guided sequence using the simulator’s fictional record and practice inbox in either mode. Allow a portal override or per-task URL. | The user can practice the six-digit verification flow and distinguish a matched PAN result from merely entering a code. The local simulator and custom portals remain available. [Portal selection](saathi/portals.py) · [PAN flow](saathi/sim_portal/pan.py) |
| Commit Wednesday 09/12/2026 at 09:27 IST · `d0afa56` | Describe a control to the planner with its label, index and filled or checked state. Resolve the actual input value locally. | This gives the worker enough information to skip completed fields while keeping their contents out of the generated control description. [DOM extraction](saathi/browser/dom_extractor.py) |
| Commit Wednesday 09/12/2026 at 14:02 IST · `bcfe2c7` | Consolidate the registry into reasoning (`qwen3:14b`) and vision (`qwen3-vl:8b`), removing the former document role. Select the Qt webview dependency on Linux. | The controller can address each model independently, including two roles on a single Ollama host. The implemented visual workflow identifies portal controls. Document OCR remains unimplemented. [Worker registry](saathi/config.py) · [Dependencies](requirements.txt) |
| Commit Wednesday 09/12/2026 at 15:03 IST · `6fb2df1` | Retry once when the reasoning worker returns no tool call. Save edited worker settings before pinging. | A prose response can recover on the next request, and the ping checks the endpoint the user just entered. [Router](saathi/workers/router.py) |

## Completion, handoffs and live view

| Time and source | Decision | Why it matters |
| --- | --- | --- |
| Commit Wednesday 09/12/2026 at 15:27 IST · `6b8f80f` | Initially retain the 25-step ceiling while fixing completion signals. Read receipt or success evidence after an action, recheck the page after inference, and stop an identical action on an unchanged page. | A successful final action could previously exhaust the limit, and retrying an unchanged form could send it twice. The ceiling itself was later superseded at 21:54. [Completion regressions](tests/test_task_completion.py) |
| Commit Wednesday 09/12/2026 at 15:27 IST · `6b8f80f` | Execute one validated tool proposal per observation. Check argument types and require an enabled control at the proposed index. | A batched response can contain actions for a page that the first click has already changed. Re-observation gives the next choice a current target. [Tool validation](saathi/workers/router.py) |
| Commit Wednesday 09/12/2026 at 15:27 IST · `6b8f80f` | Use vision as a backup for ambiguous UI controls. Send up to four isolated control crops, validate labels against their DOM indices and pass the labels through reasoning and policy. | An icon can be identified without transferring the user’s live viewport to a model. The reasoning worker chooses the action and the controller checks it. [Vision regressions](tests/test_vision_controls.py) |
| Commit Wednesday 09/12/2026 at 15:27 IST · `6b8f80f` | Version task updates, reject stale snapshots, resynchronize over REST after a disconnect and close subscriptions at terminal state. | A delayed response should never make a finished task look active again. [Client state transport](frontend/src/api.js) |
| Commit Wednesday 09/12/2026 at 21:29 IST · `ce64937` | Enable clicks, scrolling and key input in Task view during eligible handoffs. Scale input to the 1200×820 viewport, attach the handoff ID and serialize input delivery with resume. | People can complete a CAPTCHA, password step or OTP in the same browser session. Stale events cannot modify the next step. [Input handling](saathi/orchestrator/engine.py) · [Input regressions](tests/test_manual_input.py) |
| Commit Wednesday 09/12/2026 at 21:29 IST · `ce64937` | Give manual control during the active handoff. Resume from the resulting page, including a PAN code the user already entered or validated. | The user can finish verification once, and the agent avoids replaying a completed validation. [Guided PAN flow](saathi/sim_portal/pan.py) |
| Commit Wednesday 09/12/2026 at 21:54 IST · `1fa069f` | Replace the global 25-step limit with goal-specific milestones. Finish when the requested outcome is visible. Keep repeated-action detection and a stall allowance that grows with the number of enabled controls observed during a milestone. | A one-step lookup can finish immediately and a long form can exceed 25 distinct actions. Milestones tell the planner what still needs to happen. The allowance bounds retries when progress stalls. [Task loop](saathi/orchestrator/engine.py) |
| Commit Wednesday 09/12/2026 at 21:54 IST · `1fa069f` | Stream Chromium JPEG frames over a dedicated binary WebSocket independently of task-state updates. Wait for each viewer’s decode acknowledgment before sending the latest frame. Use periodic stills for subscribers if screencast startup fails. | The user can watch between tool calls. Dropping superseded frames keeps a slow viewer close to the current page. End-to-end latency on the owner’s Linux installation still needs measurement. [Streamer](saathi/browser/live_view.py) · [Decoder](frontend/src/screen-stream.js) |

## Finish lines and evaluation

| Time and source | Decision | Why it matters |
| --- | --- | --- |
| Recorded Thursday 10/12/2026 at 13:41 IST · working tree | Show the proposed finish line for confirmation before form interaction. An editable worker plan distinguishes lookup, draft, submission and other outcomes. Guided flows show their fixed finish line. | “Prepare” should end at the review page. “Submit” needs final approval and a portal acknowledgment. Confirming the plan grants permission to start the workflow. Final submission still has its own approval. [Planner](saathi/workers/router.py) · [Review UI](frontend/src/components/ChatPanel.jsx) |
| Recorded Thursday 10/12/2026 at 13:41 IST · working tree | Accept mid-task instructions on steerable worker tasks. Version those instructions, discard older proposals and pending approvals, and confirm the revised plan. Finish a browser action already underway before accepting the change. | “Leave it as a draft” must invalidate a pending submit. Instructions apply prospectively, so previously issued browser actions remain part of the task history. [Orchestrator](saathi/orchestrator/engine.py) |
| Recorded Thursday 10/12/2026 at 13:41 IST · working tree | Ask one concrete question when an ambiguous choice remains. Ground it to a control where possible and highlight the target during the handoff. | The user can supply intent, such as which address to use. The highlighted control makes the question easier to answer. [Viewport](frontend/src/components/TaskViewport.jsx) |
| Recorded Thursday 10/12/2026 at 13:41 IST · working tree | Provide a result card with the finish line, outcome, available reference and any remaining user action. Support copying and saving it as text. Keep draft preparation, submission and portal approval distinct. | The user can retain what the portal showed after the browser closes. A prepared local simulator form lasts only for that browser session. [Result card](frontend/src/components/TaskResult.jsx) |
| Recorded Thursday 10/12/2026 at 13:41 IST · working tree | Use paired simulator cases for preparation, submission and steering during final approval. Count completion and extra actions beyond the requested stopping point. Permit an opt-in run with the configured workers. | The same portal can test different user intentions. The scripted worker isolates controller behavior. The opt-in run also evaluates the actual models. [Paired regressions](tests/test_paired_finish_lines.py) |
| Recorded Thursday 10/12/2026 at 13:41 IST · owner instruction | Use Linux as the deployment and verification target. For the handed-off implementation, leave builds, runtime tests and live inference checks to the owner. | This shared workspace is a Windows checkout. Source inspection establishes what was edited. The owner’s Linux run establishes behavior, model availability and latency. The recorded handoff carries no pass result for the latest implementation. [Linux setup and verification](setup.md) |

## Project documentation

| Time and source | Decision | Why it matters |
| --- | --- | --- |
| Recorded Thursday 10/12/2026 at 13:43 IST · owner request | Keep a short [README](README.md), a Linux-first [setup guide](setup.md), this dated decision log, and a [contributor handoff](AGENTS.md). Date each decision and each operational section in IST. Label Git and documentation times by source. | A new agent can identify its checkout, find the relevant code and see which Linux checks are pending without reconstructing the conversation. |
| Recorded Thursday 10/12/2026 at 18:43 IST · owner request | Refresh generated sections from source during commits and record staged changes here. Offer worktree refresh, watch mode, and a read-only check. Keep decision rationale in dated authored entries. | Hooks capture the same source snapshot that is being committed, including partial commits. Source changes have a timestamp and fingerprint. People supply the explanation for a design decision. [Hook setup](setup.md#keep-documentation-current) |

## Generated repository facts

<!-- saathi-docs:start -->
*Refreshed Thursday 10/12/2026 at 18:58 IST.*

Source fingerprint · `4fb2effe21e1`

The source fingerprint identifies the code described by the generated sections in this checkout.
<!-- saathi-docs:end -->

## Recorded source changes

Git hooks add a dated record of staged source changes. Add the reasoning for significant changes to the decision entries above.

<!-- saathi-docs:commit-history -->

- Staged Thursday 10/12/2026 at 20:15 IST · source `4fb2effe21e1` · 19 files in frontend, saathi, scripts, tests. <!-- staged-source:1fa069f5f1d56b12ea766b8cd367f0ea59c56ff4:4fb2effe21e1dbb2e13c94021ec43e80f5986d0b57fb90eb07b84c8abe04e329 -->
