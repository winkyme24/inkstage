# Backlog — postponed work and the decisions already made for it

> 中文摘要：这里记录被有意延后的工作，以及审查时已经定下的规则。等到要做的时候，从这里拆出正式的任务文件。这里的内容现在都不要实现。

Nothing here is to be implemented until it becomes a numbered task file. The notes under each item are constraints that task must respect.

## Next up

### Story-layer design (`docs/design/story-layer.md`) — before any story table
A design document, not code. It must settle:
- whether a **fact** is a first-class record with an id (knowledge ledger, retcon analysis and "debts" all depend on it)
- how **story time** is represented and ordered (exact dates, fuzzy times, flashbacks; writing order differs from story order)
- who records a scene's dependencies on facts, and how the author confirms them
- scene versions, canon, and what "finalising" a scene writes

### Frontend shell and Docker
Login, settings (keys, usage), project list, playground. `docker compose up` for self-hosting.

### First writing features (phase 1 of the roadmap)
Project settings, character cards, world entries, idea pool, single-question help, logic and period review, import/export. Depends on the story-layer design.

### Background runner for multi-call actions
In-process asyncio tasks, status in the database, progress over SSE (`AGENTS.md` tech stack). Build it with the first feature that makes several model calls.

## Later

### Admin console API
- HTTP endpoints for creating, disabling and re-roling accounts; reading the audit log; viewing another user's content.
- Every one of them applies the hard rules in `AGENTS.md` rule 4, in particular **target strictly below the actor** — including content views (a `super_admin` must not be able to read the admin's or another `super_admin`'s projects).
- Content views go through `unscoped(reason)` and write `content.viewed`. Decide then whether listing counts as viewing.
- Record refused attempts as well as successful actions.
- User groups, if wanted, need their own table and design; nothing refers to groups today.

### API tokens
For the "every feature has an API" promise. Add beside the cookie in `get_current_user`.

### Platform key pool and credits (hosted version)
- Credentials owned by the platform; routing weights and per-user assignments.
- **The billing source of an action is fixed when the action starts.** No failover from a user's own key to the platform pool, or the reverse, in the middle of an action.
- Credits are integers in an append-only ledger. Balance checks and reservations take a row lock on the user so concurrent actions cannot both spend the same balance.
- Action lifecycle: rough estimate (upper bound from `max_tokens`; clearly labelled approximate) → reserve → run → settle. A failed action is charged for what it actually used. A stale reservation is released by the same reaper that marks actions `interrupted`. Define what happens when actual cost exceeds the reservation before writing code.
- One conversion rate from USD to credits, not two multipliers.
- Operator top-up limits need a per-day total as well as a per-transaction cap.
- Runtime-editable prices need price history; today's `unit_price_per_million` on each usage line already keeps past records correct.

### Other capabilities
Image, audio, video, 3D adapters and their units (`image`, `second`).

## Decisions for the project owner (not coding tasks)

- **Contributor agreement** (CLA or DCO) before the first outside contribution is merged.
- **Admin access to user content**: make it a deployment setting and state it in the terms of service before opening to other users.
- **Cross-vendor review with a single key**: what the review panel does when a user has keys for only one provider.
- **Cost per scene**: estimate actors × versions × reviewers against the monthly budget before building the scene workbench.
- **Project plan**: v0.3 predates several decisions (name, licence, open-source timing, key storage). Publish a v0.4 or move the settled parts into `docs/`.
