PROJECT RULES: Saathi x browser-use integration

The plan files live in docs/browser-use/. Wherever any file says docs/integration/, read it as docs/browser-use/. Never create a docs/integration folder. Write new files (BASELINE.md, SPIKE_REPORT.md, LIBRARY_NOTES.md, DEMO_REPORT.md) into docs/browser-use/.

At the start of every session, read in this order:
1. docs/integration/CONTEXT.md
2. docs/integration/EVIDENCE.md
3. docs/integration/DECISIONS.md
4. docs/integration/TRACKER.md
5. The docs/integration/BUILD.md entry for the current task
Then run: python docs/integration/verify_evidence.py --saathi-root .
If anything FAILS, stop and report the failing IDs. Do not build on stale evidence.

Evidence discipline (most important):
- Only rely on library or repo behavior that is listed as VERIFIED in EVIDENCE.md, or that you verify yourself in this session by running code (inspect.signature, reading site-packages source, a small test). Then add it to EVIDENCE.md in the same commit.
- Never invent an API name, parameter, hook, or behavior. If unsure, say UNVERIFIED and write a probe or ask me.
- Cite evidence IDs (S-xx, B-xx, U-xx) in code comments and in the tracker Evidence column.
- If EVIDENCE.md and the real code disagree, the real code wins: stop, report, and propose the correction.

Working rules:
- Exactly ONE task per run. Never start the next one.
- Stay inside the task's file scope. Legacy engine behavior and the UI contract do not change unless the task says so.
- Fake data and /sim-portal only. Never real portals or personal data. No secrets in code, logs or the tracker.
- Autonomous browser-use runs only inside a VM or container, never on a logged-in browser profile.
- Unit tests use fakes. Tests needing a real browser are marked @pytest.mark.browser.
- Report honestly: if a test fails or a step was skipped, say so. Do not mark a task DONE to look finished.
