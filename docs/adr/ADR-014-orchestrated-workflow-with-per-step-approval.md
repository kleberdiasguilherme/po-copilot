# ADR-014: Agents — orchestrated workflow with per-step human approval

## Status

Accepted — 2026-12-17

Supersedes: none. Superseded by: none. Builds on ADR-007 (cost guards), ADR-009 (demo model and bring your own key), ADR-011 (anonymous workspaces, retention and limits) and ADR-013 (evaluation strategy).

## Context

F7 automates the preparation of work: turning a problem statement into a story with evidence, suggested priority values and a place on the roadmap. Every piece already exists on its own (F1 retrieval, F2 story with evidence, F4 value suggestion, F5 roadmap). What is new is chaining them.

Two ways to chain them:

- **An autonomous agent** — a model in a loop that decides which tool to call next, until it judges the task done.
- **An orchestrated workflow** — a fixed sequence of known steps written in code, where the model is called only inside a step.

The constraints are the same as everywhere in this project: a small prepaid demo balance, a free-tier server, and the principle that the user always knows where they are, what comes next and why. And F7's own rule: the agent prepares, the human approves, everything is auditable.

## Decision

1. **A fixed sequence, not an agent loop.** The "refinement package" (`/workflow`, US-080) is always: **context → story → suggested priority → suggested horizon**. No model decides which step runs or how many times.
2. **Every step stops for a human decision.** The user **approves, edits or discards** the step's output before the next step starts. The server enforces the order: each step's endpoint receives the approval of the previous step and checks the run's stage (`workflow_runs.stage`); a step called out of order is refused with 409 and no model call.
3. **The next step uses the approved version.** Approving the story sends the story as the user left it (edited or not) to the priority step; the value suggestion is computed from that version, never from the generated one. Approving the context sends the passages the user kept; the story is generated only from them. The approved versions and the decision (`approved` / `edited` / `discarded`) are stored in the run.
4. **The model is called only where judgement is needed.** Context is a vector search (no model). The story and the value suggestion are one model call each. The horizon is **computed in code** from where the item would rank by RICE among the workspace's open items (at least as high as the weakest Now item → Now; else the same for Next; else Later; with nothing on the roadmap yet, the thirds of the ranking decide), with the reason shown. Effort stays the user's input.
5. **Cost is bounded and visible.** In the free demo, **one workflow counts as one generation** of the demo quota (per IP and per day), taken at its first model call, with an internal cap of **4 model calls** — enough to regenerate each AI step once. With the user's own key, each call goes through the BYOK limit, as in the generator. The run counts calls, tokens and estimated cost, and the screen shows them after every step with the mode.
6. **Nothing is written before the last approval, and nothing leaves the workspace.** Finishing saves the approved story (with its sources and a version marked user/AI) and creates the backlog item with the approved values and horizon, in one transaction. External actions (Linear, F7-S3) come later and will need their own confirmation screen showing exactly what is sent; there is no "always approve".
7. **Text stays in the workspace.** The description, passages and story live in `workflow_runs` and leave with the workspace (ADR-011); only the newest 20 runs of a workspace are kept. The log carries ids, counts, tokens and cost, never the text.

## Consequences

- More predictable, cheaper and easier to audit than an agent: the worst case per demo workflow is 4 Haiku calls (~US$0.01), and the sequence is the same every time.
- Less flexible: a step the sequence does not have cannot happen. Adding one is a code change, reviewed like any other.
- The approval is a click per step. That is the point, but it makes the workflow slower than a one-shot generator; the generator stays for quick stories.
- The run row already records what was generated, what was approved and the decision per step. Session 2 adds the `audit_log` (sources, model, cost, approver, edits before approval) and its timeline screen on top of it.
- Scheduled or recurring automation stays out: it would need a paid cron or a CI job holding a secret.
