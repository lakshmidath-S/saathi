# Saathi × browser-use Spike Harness (Phase 1)

Throwaway probes for Phase 1 assumptions (`U-01`–`U-07`). No Saathi source files under `saathi/` or `frontend/` are modified here.

## 1. Rootless Container Sandbox (`OQ-2`, `I-7`, `B-10`)

Autonomous `browser-use` probes run **only** inside a rootless `podman` container (never directly on the host):
- The repo working copy is mounted **read-only** (`/app:ro`).
- Only `spike/` and `docs/browser-use/` are mounted **writable** (`:rw`).
- No host home directory, host browser profile, SSH keys, or credentials files are mounted.
- Model settings/keys (`SPIKE_LLM_BASE_URL`, `SPIKE_LLM_MODEL`, `SPIKE_LLM_API_KEY`) are passed **only** as ephemeral env vars (`-e VAR`), never hardcoded or written to disk.
- `ANONYMIZED_TELEMETRY=false` and container-local `HOME=/tmp/bu-home`, `BH_RUNTIME_DIR=/tmp/bh-run`, `BH_TMP_DIR=/tmp/bh-tmp` are set inside `spike/Containerfile`.

Build the spike container image (once, from the repo root):

```bash
podman build -t saathi-spike:latest -f spike/Containerfile .
```

Exact container run command (SELinux Enforcing on Fedora uses `--security-opt label=disable` so the read-only host repo isn't relabeled while kernel `:ro` / `:rw` mount permissions remain enforced):

```bash
podman run --rm \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/spike:/app/spike:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY=false \
  -e SPIKE_LLM_BASE_URL \
  -e SPIKE_LLM_MODEL \
  -e SPIKE_LLM_API_KEY \
  -e SPIKE_CANARIES \
  saathi-spike:latest \
  python -m spike.t1_1_proxy_probe
```

For offline plumbing testing without a model (mock OpenAI upstream or scripted `FunctionModel` inside the container):

```bash
podman run --rm \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/spike:/app/spike:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY=false \
  saathi-spike:latest \
  python -m spike.t1_1_proxy_probe --mock

# P-0: scripted FunctionModel + Playwright CDP attach feasibility probe
podman run --rm \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/spike:/app/spike:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY=false \
  -e SPIKE_MODEL=scripted \
  saathi-spike:latest \
  python -m spike.p0_scripted_cdp
```

## 2. Recording Proxy (`spike/recording_proxy.py`)

Stand-alone CLI:

```bash
# Forward to SPIKE_LLM_BASE_URL (or --upstream)
python -m spike.recording_proxy --port 8787 --log spike/proxy_requests.jsonl

# Offline mock upstream
python -m spike.recording_proxy --port 8787 --mock-upstream --log spike/proxy_requests.jsonl

# Print summary table from an existing log
python -m spike.recording_proxy --summary spike/proxy_requests.jsonl
```

### Report Format (`JSONL`, one object per HTTP request)

Full request bodies and `Authorization` / `x-api-key` headers are **never** logged by default (`include_bodies=False`). Each JSON line records:

| Field | Type | Description |
|---|---|---|
| `seq` | `int` | Monotonic request counter |
| `timestamp` | `str` | UTC ISO-8601 timestamp |
| `method` / `path` | `str` | HTTP method and route (e.g. `POST /v1/chat/completions`) |
| `model` | `str \| null` | Model name from JSON body |
| `stream` | `bool` | Whether streaming (`stream=true`) was requested |
| `size_bytes` | `int` | Raw request payload byte length |
| `message_count` | `int` | Number of messages/input items |
| `message_roles` | `list[str]` | Ordered message roles (`system`, `user`, `assistant`, `tool`, `instructions`) |
| `has_images` | `bool` | `true` if any message part is `image_url`, `image`, or `input_image` |
| `image_count` | `int` | Total number of image parts in the request |
| `canary_hit` | `bool` | `true` if any configured canary string appeared in the raw body |
| `canary_matches` | `list[str]` | Matched canary **labels** (never raw secret values) |
| `response_status` | `int` | Upstream HTTP status code |
| `response_size_bytes` | `int` | Upstream response byte length |
| `latency_ms` | `float` | Round-trip forwarding latency in milliseconds |

## 3. Shared Harness (`spike/common.py`)

- Forces `os.environ["ANONYMIZED_TELEMETRY"] = "false"` prior to importing `browser_use`.
- `build_llm(proxy_base_url=..., scripted_turns=...)` builds `browser_use.ChatOpenAI` from `SPIKE_LLM_BASE_URL`, `SPIKE_LLM_MODEL`, and `SPIKE_LLM_API_KEY`, or a local `pydantic_ai.models.function.FunctionModel` via `build_scripted_model(...)` when `SPIKE_MODEL=scripted` (`default_judge_flag()` returns `False` in scripted mode).
- `SPIKE_MODEL=scripted` runs in-process for plumbing probes (`P-0`, `P-1`, `P-2`, `P-5`, `P-7`) and makes no HTTP calls (so it does not test HTTP proxy logs or real-LLM behavior).
- `build_browser(...)` builds an explicit `Browser("chromium", ...)` or `Browser(cdp_url=...)` (never cloud default `Browser()`).
- `start_sim_portal()` serves Saathi's `/sim-portal` locally on `127.0.0.1` for offline probes.
