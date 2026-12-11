# Saathi vault build context

Build in `~/Projects/saathi`. A user selects several PDFs or photos in the Saathi desktop app, reviews facts extracted by the vision worker, and can then ask Saathi to fill a form. The same session can supply a selected original when the form needs an attachment.

## Where to look

| Question | Source |
|---|---|
| What should we build, including data shapes, routes and milestone acceptance? | [Master plan](../VAULT_MASTER_PLAN.md), §§1–5 |
| Which product decisions has the owner settled? | [Decision index](DECISIONS.md) |
| What can I implement and how do I verify it? | [Build cards](BUILD.md) |
| What is underway, completed, blocked or awaiting a live check? | [Tracker and evidence](TRACKER.md) |
| What should I paste into a fresh agent session? | [Prompts](PROMPTS.md) |

## Runtime and starting point

The controller runs the React/pywebview app, FastAPI, the vault, policy checks and Playwright. The configured vision machine receives document pages and runs `qwen3-vl:8b`. The reasoning machine plans form actions using field and document keys. The controller supplies confirmed values and approved original bytes at execution time.

At source revision `6b8f80f`, [the API](../../saathi/api/server.py) creates [ReferenceVault](../../saathi/vault/interface.py), which seeds example values and supplies placeholder files. The [vision router](../../saathi/workers/router.py) labels browser controls. The [Vault Reference tab](../../frontend/src/components/LiveWorkspacePanel.jsx) exposes the reference data. The [PAN practice flow](../../saathi/sim_portal/pan.py) asks the portal to fill its own practice record. For vault acceptance, use the [local income form](../../saathi/sim_portal/routes.py) with facts selected through the real review UI. See master plan §2 for the rest of the integration points.

This is a historical starting point. Use the tracker evidence and current checkout for today's implementation status. Saathi has its own V0–V8 sequence. Earlier browser-agent milestone IDs and test totals belong to a different repository.
