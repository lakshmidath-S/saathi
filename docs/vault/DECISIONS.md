# Vault decisions

The [master plan](../VAULT_MASTER_PLAN.md) §§1–4 specifies these behaviors in full. The IDs below let a task or review refer to the owner's decision and its acceptance test.

| ID | Owner decision | Where to demonstrate it |
|---|---|---|
| D1 | Users select multiple PDFs or images in Saathi. The controller sends pages to its configured vision worker running `qwen3-vl:8b`. | V2.2, V3.1, V6.1, V8.2 |
| D2 | Documents contribute to one shared profile. Start with predefined keys. A proposed new key needs user approval, and its value needs confirmation. | V1.1, V4.2, V6.2 |
| D3 | The user can inspect, correct, accept or skip a proposed value. Only confirmed values enter the profile. | V3.2, V4.2, V6.2 |
| D4 | Imports always skip an occupied key, even if the incoming value differs. Only an explicit manual edit replaces a saved value. | V1.2, V4.2, V5.1 |
| D5 | When documents disagree on an unsaved key, show the distinct candidates and their source pages. The user chooses one, corrects it or skips. Completion order never selects the winner. | V4.1, V6.2, V8.2 |
| D6 | Only the confirmed profile and approved key definitions persist as encrypted JSON. Saathi opens it automatically under the OS user account, with no separate vault password. | V1.2, V5.1, V8.2 |
| D7 | Selected originals remain available for attachments during the controller session. A restart expires Saathi's originals, previews and drafts. The user's source files remain theirs. | V2.1, V5.2, V7.2, V8.2 |
| D8 | Saathi uses confirmed facts to fill supported forms. The reasoning worker receives keys, and the controller supplies values to the browser. Preserve the existing approval, OTP and submission handoffs. | V5.1, V7.1, V7.2, V8.2 |

## Engineering choices

The master plan proposes OS credential storage, authenticated encryption with atomic replacement, memory-backed session files, PDF/JPEG/PNG as initial formats, bounded resource use, and one vision request per page. The exact starting limits, suggested adapters and route shapes are in §§3–4. Measure these on the target systems and record material changes with their evidence.

## Changes

For changes to D1–D8, record the specific question under **Blockers and owner decisions** in [TRACKER.md](TRACKER.md). After the owner answers, date the outcome, update the affected contract in the master plan, then update this index and affected cards. For a routine engineering choice within the contract, record the choice and its test evidence on the task.
