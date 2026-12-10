# Saathi

*Reviewed Thursday 10/12/2026 at 13:41 IST.*

Saathi helps a person complete administrative paperwork in a browser. You give it a goal, review where it should stop, and watch it work in **Task view**. For example, “Prepare the income certificate application” ends at the simulator’s review page. “Submit the income certificate application” requires your approval and a portal acknowledgment.

## Start on Linux

*Reviewed Thursday 10/12/2026 at 13:41 IST.*

With the project’s Python environment active and the frontend built, run this from the repository root and open `http://127.0.0.1:8000` in your browser. For dependencies, worker configuration, frontend rebuilds, and test commands, see the [setup guide](setup.md).

```sh
python main.py --headless-api
```

Under **Target portal**, choose **Local income certificate demo** to try the two goals above with fictional data. Choose **Ollama Workers** to use the reasoning planner and its vision fallback. The default hosted e-Filing practice portal also offers a guided **Verify PAN Status** workflow.

## Working on Saathi

*Reviewed Thursday 10/12/2026 at 13:41 IST.*

- **Joining the project or resuming a task?** Start with the checkout status, code map, and pending Linux checks in [AGENTS.md](AGENTS.md).
- **Changing how the agent plans, pauses, or stops?** Read the dated decisions and their rationale in [decision.md](decision.md).
- **Making a fresh clone?** Install the Git hooks once to refresh generated documentation on every commit. [Hook setup](setup.md#keep-documentation-current)

## Generated repository facts

<!-- saathi-docs:start -->
*Refreshed Thursday 10/12/2026 at 18:58 IST.*

Source fingerprint · `4fb2effe21e1`

- Hosted practice portal · <code>https://saathi-pan-practice.adaptablejewel17.chatgpt.site/</code>
- Local simulator path · <code>/sim-portal</code>
<!-- saathi-docs:end -->
