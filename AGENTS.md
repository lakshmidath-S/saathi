# Working on the Saathi vault

These instructions apply when a task touches the Saathi vault, document extraction, review, or their browser and UI integrations.

1. Read [the project context](docs/vault/CONTEXT.md), [owner decisions](docs/vault/DECISIONS.md), and [the live tracker](docs/vault/TRACKER.md). Run `git status --short --branch --untracked-files=all` and `git log -5 --oneline`. Check any open work against the actual files, including untracked files.
2. For implementation, resume the active task or select the first eligible TODO row in tracker order. Read its [build card](docs/vault/BUILD.md) and the corresponding acceptance criteria in the [master plan](docs/VAULT_MASTER_PLAN.md). For an audit or planning request, stay within that request.
3. Update the tracker when starting, resuming, or handing off work. Finish one card at a time. If the owner asks for the whole build, continue through eligible cards in the same run. Preserve unrelated edits.
4. Exercise the real entry point the card changes. Use synthetic documents and a temporary profile for repeatable tests. Keep personal values, original pages and credentials out of test evidence. Record the checks, counts, failures and remaining manual work in the tracker.
5. Mark DONE when the card's exit and verification checks are evidenced. A missing test file can produce a successful discovery command with zero tests. Check the actual test count. Record live-device results separately from mocked results.
6. If code, tracker and plan disagree, identify the discrepancy before relying on the affected task. Take routine engineering decisions within the plan. Ask the owner if a change would alter confirmed product behavior, then record their decision.
