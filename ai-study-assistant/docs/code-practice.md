# Code practice

Python submissions are judged in a sandbox, with deterministic error diagnosis + 3-level hints, an RL-adjusted level, streak/badges,
and a multi-agent problem-authoring pipeline. Every right/wrong conclusion is deterministic code run in the sandbox; the LLM only phrases hints
and drafts problems.

```
Browser ──POST /api/practice/problems/{slug}/submissions──► backend-ai ──Celery (queue practice)──► practice-worker
     ▲                                                                                          │ HTTP + token
     └──── WebSocket /api/practice/ws ◄── Redis pub/sub ◄── verdict, streak, level ◄───────────┤
                                                                                     judge (nsjail, judge_net)
```

- **Level 1–2 hints** search the learner's uploaded documents (hybrid search, only their own documents) for the passage about
  the concept behind the error (recursion, complexity, reading data...) and cite it right under the hint. Only passages with
  cosine similarity >= `PRACTICE_MATERIAL_MIN_SIMILARITY` (default 0.45) are cited. **Level 3** is the smallest counterexample, found
  by running the submission side by side with the reference solution.
- **Level (RL)**: the same policy as the quiz (`app/rl/agent.next_index`), with its own signal for code
  (`app/rl/reward.compute_practice_reward`): solving with few wrong attempts and few hints => level up; 3 wrong attempts without solving
  => level down. The level only changes when the evidence points the right way (solving an easier problem doesn't level up, getting stuck on a harder one doesn't level down).
  `GET /api/practice/me/level` returns the level and the next problem to do.
- **Streak + badges** are counted in Vietnam time, only for the first AC of each problem; draft problems don't count.

## Setup

1. Add to `.env`:

   ```bash
   JUDGE_TOKEN=<openssl rand -hex 32>   # required; shared by the backend and the judge
   JUDGE_URL=http://judge:8080
   JUDGE_MODE=http                       # "local" = run without a sandbox, only for trying on a dev machine
   # Optional: PRACTICE_MATERIAL_MIN_SIMILARITY=0.45, PRACTICE_WORKER_CONCURRENCY=4, JUDGE_MAX_PARALLEL=4,
   #           PRACTICE_LLM_HINTS=true, PRACTICE_COUNTEREXAMPLE_RUNS=40
   ```

2. Start and check the sandbox (the `judge` container runs `privileged` so nsjail can create namespaces):

   ```bash
   docker compose up -d --build
   docker compose exec judge python -m judge.selftest
   ```

3. Load the sample problems and grant admin rights:

   ```bash
   docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
   docker compose exec backend-ai python -m scripts.set_role <email-or-username> Admin
   ```

The database schema has one source: `backend-ai/scripts/migrations/*.sql`, applied in file-name order. An empty
Postgres volume is initialised from them, and an existing database is upgraded automatically when the backend starts
(`AUTO_MIGRATE_SCHEMA`). Every file is idempotent and never deletes user data. If auto-migration is turned off, run
them all in order:

```bash
for f in backend-ai/scripts/migrations/*.sql; do
  docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" < "$f"
done
```

To change the schema, add a new numbered file (e.g. `008_feature.sql`) and update the SQLAlchemy models. Keep every
statement idempotent (`IF NOT EXISTS` / `IF EXISTS`): the files run again at every backend start.

## Authoring problems with AI (multi-agent)

Administrators go to **Problem admin → Generate with AI**. Pipeline: Author → Reference solver → Test designer → *sandbox runs
the reference solution* → Independent solver (reads only the statement) → *compare results in the sandbox*, on a mismatch the Arbiter decides → Reviewer.
Generated problems are always in **draft** status; each agent's log and the level of agreement are shown for the administrator to review.
Format for handwritten problems: `backend-ai/problems/README.md`.

## Deployment

The CD workflow also builds and pushes the `judge` image (`backend-ai/Dockerfile.judge`), and after every deploy runs
`docker compose exec -T judge python -m judge.selftest` — if the sandbox doesn't isolate correctly, the release is rolled back.
On the server, `docker-compose` must point the `judge` service to `ghcr.io/<owner>/<repo>/judge:${IMAGE_TAG}`.
