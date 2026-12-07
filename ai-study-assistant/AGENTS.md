# Repository guidance

## Scope and source of truth

- Apply the user's requested scope first. Read [SPEC.md](SPEC.md) for the
  architecture and acceptance criteria, [TASK.md](TASK.md) for the rollout
  sequence, and [README.md](README.md) for the existing local workflows.
- Check the working tree before editing and preserve user changes. Path
  references in this file are relative to this application directory. Observe
  more specific guidance in nested directories when present.
- Work on the requested milestone. Use independently verifiable changesets
  with tests and a rollback path for each service boundary.

## Architecture and compatibility

- Treat FastAPI as the public boundary for authentication, family policy, and
  authorization. Preserve browser contracts, status and error semantics, SSE
  and WebSocket formats, child-mode behavior, and server-driven quiz
  difficulty.
- Resolve document scope from the authenticated user. Reuse the personal and
  family, grade, series, administrator, and shared-material rules across
  catalog, retrieval, citations, cache, and quiz. Keep practice hints scoped
  to the access rule for that feature.
- Give each service one authoritative data owner. Exchange data through
  versioned HTTP contracts or messages. Store IDs and versions across
  boundaries, and apply migrations through the component that owns the
  affected state.
- Preserve the existing Celery priorities and Judge sandbox. Design queue
  handlers for duplicate delivery, retries, out-of-order status updates, and
  process restarts. Cover upload and deletion races, outdated revisions,
  partial failures, and pending jobs during rollout.
- Reuse domain logic, dependencies, and the Compose topology where practical.
  Keep credentials in environment or secret stores, public ports confined to
  the browser-facing components, and prompts, child data, and submission
  contents out of operational logs. Use synthetic or local test data for
  verification.

## Verification

- In `backend-ai/`, use the dependency and test setup in
  [the CI workflow](.github/workflows/ci.yml). Run focused `pytest` and
  `ruff check .`. Expand testing for shared contracts and migrations.
- In `frontend/`, run `npm run lint` and `npm run build` for frontend
  changes.
- Validate Compose configuration when deployment definitions change. Use the
  grade 6 demo and seeded practice problem for relevant smoke tests. For
  changes that affect Judge wiring or execution, run the existing self-test
  when the Judge is available.
- Record commands and results, which dependencies were live, and which
  checks were blocked. Use comparable cold and warm workload samples for
  performance claims. Update the applicable task and acceptance criteria
  after verification.
