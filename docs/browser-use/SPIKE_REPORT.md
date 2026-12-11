# SPIKE_REPORT — Saathi × browser-use Phase 1 Probes

## T1.1 — Probe harness, rootless container, and recording proxy (`P-4 tooling`)

- **Date:** 2026-12-11
- **Status:** `T1.1` **DONE** (`P-0`, mock proxy, and `U-04` offline scripted payload **VERIFIED**; real HTTP payload verified at lab)
- **Files added:** `spike/Containerfile`, `spike/__init__.py`, `spike/recording_proxy.py`, `spike/common.py`, `spike/p0_scripted_cdp.py`, `spike/p4_scripted_payload.py`, `spike/p4_output.json`, `spike/t1_1_proxy_probe.py`, `spike/test_proxy_unit.py`, `spike/README.md`, `spike/t1_1_proxy_log.jsonl`
- **Model state (`OQ-1`):** `(C) none yet` — lab Ollama machines unreachable from laptop; laptop lacks compute for local models; no `SPIKE_LLM_*` env vars set.

### Container sandbox verification (`OQ-2`, `I-7`)

- **Build command:**
  ```bash
  podman build -t saathi-spike:latest -f spike/Containerfile .
  ```
  - **Observed result:** exit `0`; built `localhost/saathi-spike:latest` (`python:3.12-slim` + `browser-use==1.0.12` + `libatomic1` + `playwright install --with-deps chromium` installing `chromium-1259` / Chrome for Testing `160.0.8195.19`). (Initial build without `libatomic1` failed at Playwright's `node` driver with `libatomic.so.1: cannot open shared object file`.)
- **Run command:**
  ```bash
  podman run --rm \
    --shm-size=512m \
    --security-opt label=disable \
    -v "$(pwd):/app:ro" \
    -v "$(pwd)/spike:/app/spike:rw" \
    -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
    -e ANONYMIZED_TELEMETRY=false \
    saathi-spike:latest \
    sh -c '
      set -e
      python -m unittest spike.test_proxy_unit -v
      python -m spike.t1_1_proxy_probe --mock
      python -m spike.recording_proxy --summary spike/t1_1_proxy_log.jsonl
    '
  ```
- **Observed results:**
  - Read-only enforcement verified in container: `touch /app/saathi/_ro_test` failed (read-only), while `spike/` was writable (`spike/t1_1_proxy_log.jsonl`).
  - `spike.test_proxy_unit`: `Ran 5 tests in 0.569s — OK`.
  - `spike.t1_1_proxy_probe --mock`: `in_container=True telemetry=False`, Chromium launched inside rootless `podman`, `Agent` visited local `/sim-portal` and finished in `2 steps, 1s`:
    - `status=completed is_done=True is_successful=True steps=2`
    - `final_result='Mock upstream finished visiting http://127.0.0.1:57119/sim-portal'`
    - `judgement_success=True desc='Mock upstream observed agent navigation and finish.'`
  - **Proxy log summary (`spike/t1_1_proxy_log.jsonl`, raw canary `CANARY_SPIKE_TOKEN_777` absent from log):**

| seq | method | path | model | size_bytes | roles | has_images | canary_matches | status | latency_ms |
|---:|---|---|---|---:|---|---|---|---:|---:|
| 1 | POST | /v1/chat/completions | mock-qwen3-14b | 9046 | system,system,user | False (0) | canary_task_token | 200 | 23.58 |
| 2 | POST | /v1/chat/completions | mock-qwen3-14b | 51147 | system,system,user,assistant,tool,user | True (1) | canary_task_token | 200 | 8.49 |
| 3 | POST | /v1/chat/completions | mock-qwen3-14b | 95372 | system,system,user,assistant,tool,user,assistant,tool,user | True (2) | canary_task_token | 200 | 9.16 |

- **What was NOT tested at the lab (`U-04` real HTTP):** Real HTTP wire payloads sent to `qwen3:14b` (Ollama `/v1`) or a hosted LLM will be checked at the lab using `spike/recording_proxy.py`.

### `U-04` offline scripted payload inspection (`spike/p4_scripted_payload.py`, 2026-12-11)

- **Command:** `podman run ... -e ANONYMIZED_TELEMETRY=false -e SPIKE_MODEL=scripted saathi-spike:latest python -m spike.p4_scripted_payload | tee /app/spike/p4_output.json`
- **Task / configuration:** `Agent(..., sensitive_data={'task_token': '<canary>', 'demo_otp': '<canary>'}, judge=True)` visiting local `/sim-portal/step3`, running `type_secret('demo_otp')` on `#otp_code`, reading `#otp_code.value` back via `js(...)`, calling `show_image(screenshot())`, calling `finish`, then letting `judge=True` run (`judge_cached`).
- **Observed payload structure (`spike/p4_output.json`, `exit 0`, `status="completed"`, `judgement_success=true`):**
  1. **Turn 1 (`agent`):** `instructions` = `7,372` chars; `ModelRequest` has `UserPromptPart` (`142` chars) with `raw_secret_hits=[]` and `placeholder_hits=["<secret:task_token>"]` (redacted before sending); tools `["python"]`, output tools `["finish_from_repl", "finish"]`.
  2. **Turn 2 (`agent`):** Appends `ModelResponse(ToolCallPart('python'))` + `ModelRequest(ToolReturnPart)`: `291` text chars with `raw_secret_hits=[]` and `placeholder_hits=["<secret:demo_otp>"]` (both `type_secret` stdout and `#otp_code.value` JS readback were redacted by REPL output redaction), plus `2` JPEG `BinaryContent` image parts (`33469` bytes each) from `show_image(screenshot())`. Note: images themselves are not pixel-redacted (`B-10`, `B-15`).
  3. **Turn 3 (`judge`, `judge_cached`):** Replays prior turns plus an appended `UserPromptPart` (`2,267` text chars, `raw_secret_hits=[]`, `placeholder_hits=["<secret:task_token>"]`) and `1` JPEG `BinaryContent` final screenshot (`33469` bytes). Note: because the scripted `ModelResponse` in turn 2 manually emitted the raw `task_token` string, that `ModelResponse` appeared verbatim in the replay (`raw_secret_hits=["task_token"]`), whereas all `UserPromptPart` / `ToolReturnPart` channels were redacted.
- **Limitation:** Because `FunctionModel` runs in-process without HTTP requests, the actual JSON wire formatting sent to Ollama `/v1` (`ChatOpenAI`) is verified later at the lab via `recording_proxy.py`.

### `T1.1` extended — `P-0` scripted CDP feasibility & `SPIKE_MODEL=scripted` plumbing (2026-12-11)

- **Approved plan change (`BUILD.md`, `DECISIONS.md` §F `D-016`):** Use Pydantic AI's in-process `FunctionModel` (`SPIKE_MODEL=scripted`) so plumbing probes (`P-0`, `P-1`, `P-2`, `P-5`, `P-7`) can run deterministically inside the container without waiting on lab model access.
- **Verified claims from `browser-use==1.0.12` (clone `/home/muzammilck/Projects/refs/browser-use` tag `1.0.12` & `site-packages`, matching cleanly via `diff -u`):**
  - `Agent(llm=...)` stores `as_chat_model(llm)` (`agent/service.py:311`), which returns any `pydantic_ai.models.Model` unchanged (`browser_use/llm/__init__.py:545-556`); `_build()` (`agent/service.py:381`) calls `_resolve_model(llm)` (`llm/__init__.py:582-590`), which returns `(llm, {})` for `isinstance(llm, Model)`. Passing `judge=False` skips the post-run judge request (`agent/service.py:638-644`).
  - `browser-use`'s test suite scripts turns with `pydantic_ai.models.function.FunctionModel` returning `ModelResponse(parts=[ToolCallPart('python', {'code': ...})])` and `ModelResponse(parts=[ToolCallPart('finish', {'success': True, 'result': 'ok'})])` (`tests/ci/test_loop.py:9-10, 99-100, 254-260`, `tests/ci/conftest.py:144-158`, `tests/ci/test_agent.py:46-65`, matching `finish` schema at `agent/loop.py:362-427`).
  - Confirmed REPL helper names (`browser_use/repl/worker.py:773-775` imports `from browser_harness.helpers import *` and pops `report_run`): `goto_url`, `page_info`, `click_at_xy`, `type_text`, `fill_input`, `press_key`, `scroll`, `capture_screenshot`, `list_tabs`, `release_tabs`, `list_browsers`, `use_browser`, `name_session`, `mark_tab`, `current_tab`, `activate_tab`, `switch_tab`, `new_tab`, `close_tab`, `ensure_real_tab`, `iframe_target`, `captcha_note`, `wait`, `wait_for_load`, `wait_for_element`, `wait_for_network_idle`, `js`, `dispatch_key`, `http_get`, `start_recording`, `stop_recording`, `recording_dir`, plus `worker.py` additions/overrides `cdp`, `screenshot`, `show_image`, `checkpoint`, `type_secret`, `secret_names`, `solve_captcha`, `upload_file`, `drain_events`, `report_issue`. Verified absent: `title()` does **not** exist (`page_info()['title']` or `js('document.title')` must be used instead).
- **Files added/updated:** `spike/p0_scripted_cdp.py` (new), `spike/common.py` (`is_scripted_mode`, `default_judge_flag`, `build_scripted_model`, `VERIFIED_REPL_HELPERS`, `build_llm(scripted_turns=...)`), `spike/test_proxy_unit.py`, `spike/README.md`.
- **Commands & observed results (`podman`, image `saathi-spike:latest`):**
  1. `podman run --rm --shm-size=512m --security-opt label=disable -v "$(pwd):/app:ro" -v "$(pwd)/spike:/app/spike:rw" -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" -e ANONYMIZED_TELEMETRY=false -e SPIKE_MODEL=scripted saathi-spike:latest python -m spike.p0_scripted_cdp`
     - **Observed note during authoring:** First run threw `TypeError: object of type 'int' has no len()` on `len(result.steps)` (`result.steps` is an `int`, unlike 0.x history lists). After fixing to `result.steps`:
     - **Observed result:** exit `0`; `INFO [browser_use.agent.loop] step 1: print("page_info:", page_info())`; `completed in 2 steps, 1s`; `status: completed is_done: True is_successful: True`; `final_result: ok steps: 2 turns: 2 error: None`; turn-2 `ToolReturnPart` observed `page_info: {'url': 'about:blank', 'title': '', 'w': 800, 'h': 600, 'sx': 0, 'sy': 0, 'pw': 800, 'ph': 600}` (previewing that `browser-harness` starts on its own `about:blank` tab even when Playwright opened a tab, which `P-1` will measure in `T1.2`).
  2. Container test + `common.py` scripted run (`SPIKE_MODEL=scripted`):
     - `python -m unittest spike.test_proxy_unit -v`: `Ran 6 tests in 0.447s — OK`.
     - `SPIKE_MODEL=scripted` `Agent(task="scripted harness check", llm=build_llm(), browser=build_browser(headless=True, allowed_domains=["127.0.0.1"]), judge=default_judge_flag()).run(...)`: `common_scripted: completed True True scripted ok 2`.
     - `SPIKE_MODEL= python -m spike.t1_1_proxy_probe --mock`: `status=completed is_done=True is_successful=True steps=2`, `judgement_success=True`, 3 logged requests (`canary_task_token` matched, raw token unprinted).

> [!IMPORTANT]
> **Scripted runs prove plumbing only (`B-16`, `B-17`).** `SPIKE_MODEL=scripted` tests in-process mechanics (Playwright CDP attach, `context.route` hold/release, `asyncio.Event` handoff timing vs `timeout`, and sequential `Browser(keep_alive=True)` reuse) and makes no HTTP calls. It says **nothing** about real-model behavior: `U-03` (`qwen3:14b` task capability), real-LLM `U-04` proxy payloads, and whether a real LLM chooses to call `request_handoff` remain **`AWAITING-LAB`**.

---

## T1.2 — `P-1` CDP attach and `P-2` request hold (`SPIKE_MODEL=scripted` plumbing)

- **Date:** 2026-12-11
- **Status:** **PASS** — `U-01` and `U-02` **VERIFIED** (plumbing only via `SPIKE_MODEL=scripted`; real-model behavior `AWAITING-LAB`)
- **Files added:** `spike/p1_attach.py`, `spike/p1_output.json`, `spike/p2_route_hold.py`, `spike/p2_output.json`
- **Command:**
  ```bash
  podman run --rm --shm-size=512m --security-opt label=disable \
    -v "$(pwd):/app:ro" -v "$(pwd)/spike:/app/spike:rw" -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
    -e ANONYMIZED_TELEMETRY=false -e SPIKE_MODEL=scripted saathi-spike:latest sh -c '
      set -e
      python -m spike.p1_attach
      python -m spike.p2_route_hold
    '
  ```

### `P-1` Observed results (`U-01`)

- Playwright launched headless Chromium (`--remote-debugging-port=<free port>`) and navigated `pw_page` to `/sim-portal`.
- `Browser(cdp_url=..., allowed_domains=["127.0.0.1"], keep_alive=True)` attached cleanly (`steps=2`, `status="completed"`, `is_done=True`, `is_successful=True`).
- **Existing page vs new tab:** `initial_info` immediately read `/sim-portal` (`title="e-District · Income Certificate"`), `initial_tabs` and `final_tabs` contained only the single existing target (`5C37A13EAE804A5F66754A535340670A`), and `acted_on_existing_target=True`.
- **Concurrent Playwright observer:** `7/7` periodic `pw_page.screenshot(type="jpeg")` calls succeeded (`0` failures), observing `27609` bytes on `/sim-portal` transition to `33946` bytes on `/sim-portal/step1` (`pw_pages=1`).

### `P-2` Observed results (`U-02`)

- Both `context.route("**/*", handler)` and `Browser(cdp_url=..., allowed_domains=["127.0.0.1"], keep_alive=True)` (`Guard` `Fetch.enable`) coexisted without conflict.
- **`hold_then_continue`:** Handler intercepted `POST /sim-portal/receipt` (`post_data="otp_code=482910&declaration=on"`), held it `0.801 s` with `server_posts_while_held=0`, then `route.continue_()` delivered `server_posts_after_release=1` and `/sim-portal/receipt` (`SAATHI-INC-2026-84721`, `receipt_ok=True`).
- **`hold_then_abort`:** Handler intercepted `POST /sim-portal/receipt`, held it `0.801 s` with `server_posts_while_held=0`, then `route.abort()` blocked submission (`server_posts_after_release=0`, `receipt_ok=False`).

---

## T1.3a — `P-6` YouTube / media-playing verifier (Playwright only, no model)

- **Date:** 2026-12-11
- **Status:** **PASS** — `U-06` **VERIFIED**
- **Files added:** `spike/p6_youtube_verifier.py`, `spike/p6_output.json`
- **Command:**
  ```bash
  podman run --rm \
    --shm-size=512m \
    --security-opt label=disable \
    -v "$(pwd):/app:ro" \
    -v "$(pwd)/spike:/app/spike:rw" \
    -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
    -e ANONYMIZED_TELEMETRY=false \
    saathi-spike:latest \
    sh -c 'python -m spike.p6_youtube_verifier | tee /app/spike/p6_output.json'
  ```

### Observed results — Local HTML5 `<video>` fixtures (container Chromium, 3.0 s window)

| Browser launch policy | Fixture | `ok` | `reason` | `paused` | `muted` | `t0` → `t1` (`delta_s`) | `play_error` |
|---|---|---:|---|---:|---:|---:|---|
| `default_autoplay_policy` | `no_video` | False | `no_video_element` | — | — | — | — |
| `default_autoplay_policy` | `paused` | False | `paused` | True | False | `0` → `0` (`0`) | — |
| `default_autoplay_policy` | `playing_muted` | True | `playing` | False | True | `0.262` → `3.270` (`3.008`) | — |
| `default_autoplay_policy` | `playing_unmuted` | False | `paused` | True | False | `0` → `0` (`0`) | `NotAllowedError: play() failed because the user didn't interact with the document first.` |
| `no_user_gesture_required` | `no_video` | False | `no_video_element` | — | — | — | — |
| `no_user_gesture_required` | `paused` | False | `paused` | True | False | `0` → `0` (`0`) | — |
| `no_user_gesture_required` | `playing_muted` | True | `playing` | False | True | `0.261` → `3.269` (`3.008`) | — |
| `no_user_gesture_required` | `playing_unmuted` | True | `playing` | False | False | `0.280` → `3.287` (`3.007`) | — |

### Observed results — Live YouTube (`https://www.youtube.com/results?search_query=ncs+copyright+free+music` → `/watch?v=Iq8LpLEupg0`)

| Browser launch policy | Stage | `ok` | `reason` | `paused` | `readyState` | `t0` → `t1` (`delta_s`) | Consent / Bot / Ad flags |
|---|---|---:|---|---:|---:|---:|---|
| `default_autoplay_policy` | initial after `goto` | False | `paused` | True | 4 | `0` → `0` (`0`) | all `false` |
| `default_autoplay_policy` | after `.ytp-play-button` click | True | `playing` | False | 4 | `1.443` → `4.449` (`3.006`) | all `false` |
| `no_user_gesture_required` | initial after `goto` | True | `playing` | False | 4 | `3.301` → `6.312` (`3.011`) | all `false` |

### Findings for `T3.3` (`verifiers/media.py`)

1. **Verifiable signal:** Checking `video` exists, `!paused`, `!ended`, `!ad_showing` (`.html5-video-player.ad-showing, .ad-interrupting`), `!consent_detected`, `!bot_check_detected`, and `currentTime` advancing (`delta_s > 0.2` over 3 s) reliably detects actual playback (`delta_s ≈ 3.01s`) vs a loaded-but-paused player (`delta_s = 0`).
2. **Autoplay policy pitfall:** With Chromium's default autoplay policy, navigating directly to a YouTube watch page leaves unmuted playback `paused=True` (`NotAllowedError` on unmuted `play()` without a user gesture); either clicking play (gesture) or launching Chromium with `--autoplay-policy=no-user-gesture-required` starts unmuted playback immediately.
3. **Not triggered in this run:** Neither EU `consent.youtube.com` interstitials, anti-bot gates, nor pre-roll ads (`.ad-showing`) appeared on this IP/video during the run, so those guard branches in `check_media_playing()` are based on DOM markers rather than live-triggered failures here.

---

## T1.4 — `P-5` handoff timing and `P-7` sequential runs (`SPIKE_MODEL=scripted` plumbing)

- **Date:** 2026-12-11
- **Status:** **PASS** — `U-05` and `U-07` **VERIFIED** (plumbing only via `SPIKE_MODEL=scripted`; whether a real LLM calls `request_handoff` remains `AWAITING-LAB`)
- **Files added:** `spike/p5_handoff.py`, `spike/p5_output.json`, `spike/p7_sequential.py`, `spike/p7_output.json`
- **Commands:**
  ```bash
  podman run --rm --shm-size=512m --security-opt label=disable \
    -v "$(pwd):/app:ro" -v "$(pwd)/spike:/app/spike:rw" -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
    -e ANONYMIZED_TELEMETRY=false -e SPIKE_MODEL=scripted saathi-spike:latest python -m spike.p7_sequential

  podman run --rm --shm-size=512m --security-opt label=disable \
    -v "$(pwd):/app:ro" -v "$(pwd)/spike:/app/spike:rw" -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
    -e ANONYMIZED_TELEMETRY=false -e SPIKE_MODEL=scripted saathi-spike:latest python -m spike.p5_handoff
  ```

### `P-5` Observed results (`U-05`)

- Registered `@tools.action(...) async def request_handoff(kind: str, message: str) -> str` awaiting an `asyncio.Event` released after `120.0 s`.
- **Does waiting count against `Agent.run(timeout=...)`?** **Yes (`agent/loop.py:1367-1379`).**
  - `run(timeout=60.0)` with `120.0 s` wait: cancelled at `elapsed_s=61.235`, `status="timeout"`, `is_done=False`, `is_successful=None`, `steps=2`, `tool_events=["entered:otp", "cancelled"]`.
  - `run(timeout=600.0)` with `120.0 s` wait: resumed cleanly at `elapsed_s=120.207`, `status="completed"`, `is_done=True`, `is_successful=True`, `steps=3`, `tool_events=["entered:otp", "human_released_at_120.0s", "resumed"]`, `tool_return_seen_by_model=["HUMAN_REPLY:otp:482910"]`.
- **Consequence for `T2.2` / `T3.1`:** Passing a generous `timeout` (such as default `1700 s`) keeps multi-minute `request_handoff` awaits alive in-process; if a human takes longer than `timeout`, Saathi detects `status == "timeout"` while idle or resumes cleanly on `Browser(keep_alive=True)`.

### `P-7` Observed results (`U-07`)

- Two separate scripted `Agent` instances ran sequentially on one shared `Browser(cdp_url=..., allowed_domains=["127.0.0.1"], keep_alive=True)`.
- **Agent 1:** Filled fake applicant name on `/sim-portal/step1`, set `sessionStorage['p7_marker'] = 'from_agent_1'`, navigated to `/sim-portal/step2?full_name=Asha+Devi`, finished in `2` steps (`status="completed"`).
- **Agent 2:** Started on the same `Browser` without re-navigating; immediately observed `same_target=True` (`4CC723BF875163052ECECE751BF3E53F`), `same_url_preserved=True`, `same_session_storage_preserved=True` (`'from_agent_1'`), heading `"Step 2: Income & Supporting Documents (Asha Devi)"`, filled `#annual_family_income="120000"`, finished in `2` steps (`status="completed"`).
