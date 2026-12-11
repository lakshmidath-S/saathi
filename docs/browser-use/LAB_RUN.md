# LAB_RUN — Exact Commands and Environment Variables

## 1. Verify LAN Ollama Worker (Machine 1)

```bash
export MACHINE_1_IP="<MACHINE_1_LAN_IP>"
curl -sf "http://${MACHINE_1_IP}:11434/api/tags"
```

## 2. T1.3b — Real Model Probes (`qwen3:14b` via Ollama `/v1` and Hosted Comparison)

### Environment Variables (`qwen3:14b`)

```bash
export ANONYMIZED_TELEMETRY=false
export SPIKE_LLM_BASE_URL="http://${MACHINE_1_IP}:11434/v1"
export SPIKE_LLM_MODEL="qwen3:14b"
export SPIKE_LLM_API_KEY="ollama"
```

### Commands (`qwen3:14b`)

```bash
podman run --rm \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/spike:/app/spike:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY \
  -e SPIKE_LLM_BASE_URL \
  -e SPIKE_LLM_MODEL \
  -e SPIKE_LLM_API_KEY \
  saathi-spike:latest \
  python -m spike.t1_1_proxy_probe --log spike/t1_3b_ollama_proxy_log.jsonl

podman run --rm \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  saathi-spike:latest \
  python -m spike.recording_proxy --summary spike/t1_3b_ollama_proxy_log.jsonl
```

### Environment Variables & Command (Hosted Baseline)

```bash
export ANONYMIZED_TELEMETRY=false
export SPIKE_LLM_BASE_URL="<HOSTED_OPENAI_COMPAT_BASE_URL>"
export SPIKE_LLM_MODEL="<HOSTED_MODEL>"
export SPIKE_LLM_API_KEY="<HOSTED_API_KEY>"

podman run --rm \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/spike:/app/spike:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY \
  -e SPIKE_LLM_BASE_URL \
  -e SPIKE_LLM_MODEL \
  -e SPIKE_LLM_API_KEY \
  saathi-spike:latest \
  python -m spike.t1_1_proxy_probe --log spike/t1_3b_hosted_proxy_log.jsonl
```

## 3. T4.1 — End-to-End Demo Runs (`SAATHI_ENGINE=browser_use`)

### Environment Variables

```bash
export ANONYMIZED_TELEMETRY=false
export SAATHI_ENGINE=browser_use
export SAATHI_SANDBOXED=1
export SAATHI_APPROVED_DOMAINS="127.0.0.1"
export SPIKE_LLM_BASE_URL="http://${MACHINE_1_IP}:11434/v1"
export SPIKE_LLM_MODEL="qwen3:14b"
export SPIKE_LLM_API_KEY="ollama"
```

### Commands

```bash
cp workers.json workers.local.json

podman run --rm \
  --network=host \
  --shm-size=512m \
  --security-opt label=disable \
  -v "$(pwd):/app:ro" \
  -v "$(pwd)/workers.local.json:/app/workers.local.json:rw" \
  -v "$(pwd)/docs/browser-use:/app/docs/browser-use:rw" \
  -e ANONYMIZED_TELEMETRY \
  -e SAATHI_ENGINE \
  -e SAATHI_SANDBOXED \
  -e SAATHI_APPROVED_DOMAINS \
  -e SPIKE_LLM_BASE_URL \
  -e SPIKE_LLM_MODEL \
  -e SPIKE_LLM_API_KEY \
  saathi-spike:latest \
  python main.py --headless-api
```

```bash
curl -sf http://127.0.0.1:8000/api/health

curl -sf -X PUT http://127.0.0.1:8000/api/workers/machine-1 \
  -H "Content-Type: application/json" \
  -d "{\"host_url\":\"http://${MACHINE_1_IP}:11434\",\"model\":\"qwen3:14b\",\"enabled\":true}"

curl -sf -X POST http://127.0.0.1:8000/api/workers/ping

curl -sf -X POST http://127.0.0.1:8000/api/tasks \
  -H "Content-Type: application/json" \
  -d '{"goal":"Complete the income certificate application on /sim-portal with fake data","start_url":"http://127.0.0.1:8000/sim-portal","mode":"workers"}'

curl -sf http://127.0.0.1:8000/api/tasks/active

curl -sf -X POST "http://127.0.0.1:8000/api/tasks/<TASK_ID>/handoff" \
  -H "Content-Type: application/json" \
  -d '{"handoff_id":"<HANDOFF_ID>","approved":true}'
```
