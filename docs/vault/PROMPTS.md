# Prompts for the Saathi vault build

Open the agent in `~/Projects/saathi`. [AGENTS.md](../../AGENTS.md) already contains the standing rules. Start with **P1** in a fresh checkout. Use **P2** for one card, or **P10** for the whole build. Use **P6** when you only want a status report. The [tracker](TRACKER.md) persists progress between sessions.

## P1 — Start

```text
Build the Saathi vault in this repository. Follow AGENTS.md and docs/vault/BUILD.md. Start V0.1 if eligible, verify the baseline and both launch modes, and record actual evidence in docs/vault/TRACKER.md. Report pre-existing failures and the next eligible card. Finish this card only. If V0.1 already has verified evidence, report its status without restarting it.
```

## P2 — Implement the next card

```text
Follow AGENTS.md. Reconcile the tracker with the checkout, resume the active card or select the first eligible TODO card. Read its build card and parent milestone. Implement, verify, and update the tracker with commands, test counts, code reference and any remaining check. Finish one card. Report its ID, status and the next eligible card.
```

## P3 — Independently verify a card

```text
Independently verify <card ID> against its build card, parent milestone criteria and tracker evidence. Inspect the actual implementation and tests, rerun the required checks, and verify a relevant failure case. Report PASS, FAIL or INCOMPLETE, with file references, commands and actual results. Explain any test skips, count of zero, or missing hardware evidence. This is a read-only review.
```

## P4 — Run the release check

```text
Check the V8.1 evidence before starting V8.2. If eligible, run the real three-machine demo from V8.2 with synthetic documents and the actual qwen3-vl:8b vision worker. Fill the release evidence table. If equipment or an observer is unavailable, record exactly what is still needed, set AWAITING-HUMAN where appropriate and give me the remaining steps. Report the rehearsal and the actual demo results separately.
```

## P5 — Supply a decision or manual result

```text
For <card ID>, the decision or observed result is: <answer, or action taken, environment and observed outcome/counts>. Record it in the tracker, update any affected decision or contract, and resume that card. Check which acceptance conditions this evidence covers before changing status.
```

## P6 — Resume with a status report

```text
Read AGENTS.md and the vault control files. Compare the tracker with git status, recent history, untracked files, relevant source and tests. Report the active card, last independently supported completion, next eligible card, missing evidence and any mismatch. State which results you reran and which you only inspected. Make no changes.
```

## P7 — Change the plan

```text
I propose this change: <change>. Identify affected owner decisions, master-plan sections, cards, dependencies and previously recorded evidence. Show the proposed documentation edits and consequences for the user workflow. Wait for my decision before changing the contract or implementation.
```

## P8 — Fix a regression in a completed card

```text
<card ID> previously passed, but <observed behavior> now fails. Reopen the card, retain its earlier evidence, reproduce the issue with a focused check and fix it. Rerun the card's checks and affected downstream checks. Update the tracker with the new results, including any completion that still needs verification.
```

## P9 — Resume a blocked card

```text
The blocker for <card ID> has changed: <what changed>. Check the recorded blocker, prerequisite statuses and the actual environment. If resolved, record the resolution and resume this card. If it persists, report the remaining dependency. Preserve any other active work.
```

## P10 — Build through completion

```text
Build the Saathi vault through V8.2 using AGENTS.md and docs/vault/TRACKER.md. Follow P2 one card at a time, record verified evidence after each, and continue automatically through eligible work. Keep the tracker current on interruption or failure. If an owner decision or hardware check is required, state the exact input still needed and complete independent eligible work. Report release completion only when the recorded real-machine demo meets V8.2.
```
