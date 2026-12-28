# 🐱 vs 🐶 Voting App

A small distributed voting app built from five containers: two web apps in different languages,
a background worker, a queue, and a database. It shows how microservices talk to each other
through Redis and PostgreSQL, and what happens to a vote when one of them stops.

![The voting page after choosing cats, next to the results page with both totals](docs/screenshot.png)

The design follows Docker's well-known
[example-voting-app](https://github.com/dockersamples/example-voting-app). What is different here:

- the worker is written in Python, and keeps one row per voter, so voting again replaces the old vote
- a vote stays in Redis until it is saved, so a crash of the worker or the database does not lose it
- both pages report a failure instead of a false "thanks" or a false 0–0
- each service can be deployed on its own, for example on Railway
- one script tests the whole running system, including those crashes

## Architecture

```
            ┌──────────────┐        ┌─────────┐        ┌──────────────┐
  browser ─>│ vote (Flask) │─push──>│  Redis  │─pop───>│ worker (Py)  │
            │   :8082      │        │  queue  │        └──────┬───────┘
            └──────────────┘        └─────────┘               │ upsert
                                                              ▼
            ┌──────────────┐                          ┌──────────────┐
  browser ─>│ result (Node)│<────── SELECT ───────────│  PostgreSQL  │
            │   :8081      │                          └──────────────┘
            └──────────────┘
```

| Service | Stack | Role |
| --- | --- | --- |
| `vote` | Python · Flask | Voting page; pushes `{voter_id, vote}` onto a Redis list |
| `worker` | Python | Takes votes from Redis and upserts them into Postgres (one vote per voter, last choice wins) |
| `result` | Node.js · Express | Results page; reads the tally from Postgres via `/api/results` |
| `redis` | Redis | Queue between the vote app and the worker |
| `db` | PostgreSQL 15 | Persistent vote storage |

Redis and Postgres publish no ports. They sit on an internal `back-tier` network that only the
three apps share; the two web pages are also on `front-tier`, where the browser reaches them.

### When something stops

| Stopped | What happens |
| --- | --- |
| Worker | Voting works. Votes wait in Redis and are saved when the worker is back. |
| Postgres | Voting works. The results page says that results are not available, then recovers by itself. |
| Redis | The voter is told that the vote was not saved. Votes already waiting are kept on disk (a crash can lose the last second). |

## Run locally

Requires Docker with Compose (Docker Desktop has both).

```bash
cp .env.example .env      # then set your own POSTGRES_PASSWORD
docker compose up --build --wait
```

- Vote: <http://localhost:8082>
- Results: <http://localhost:8081>

Each browser gets a `voter_id` cookie, so voting again changes your vote instead of adding one.
This is a demo without accounts: another browser, or deleting the cookies, gives another vote.

Stop it with `docker compose down`; add `-v` to delete the votes as well.

## Configuration

| Variable | Service | Default |
| --- | --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | db (via `.env`) | `postgres` / `postgres` / `votes` |
| `DATABASE_URL` | worker, result | built from the values above in `docker-compose.yml` |
| `REDIS_URL` or `REDIS_HOST` | vote, worker | `redis` |
| `RESULT_URL` | vote | `http://localhost:8081` (where "View results" leads) |
| `VOTE_URL` | result | `http://localhost:8082` (where "Back to voting" leads) |
| `PORT` | vote, result | `80` |

Use only letters and digits in the password, because it becomes part of a URL.

## Deploying to Railway

Each folder (`vote/`, `result/`, `worker/`) deploys as its own Railway service from its
Dockerfile. Add the Redis and PostgreSQL plugins, then reference their `REDIS_URL` and
`DATABASE_URL` variables in the services. Set `RESULT_URL` on `vote` and `VOTE_URL` on `result`
to each other's public address. Railway sets `PORT` automatically. Run a single worker.

## Tests

The end-to-end test uses the running stack, and needs to start from an empty database:

```bash
docker compose down -v      # deletes all votes
docker compose up -d --build --wait
./tests/smoke-test.sh
```

It votes, changes a vote, sends invalid votes, and stops the database, the queue and the worker
to check that no accepted vote is lost. GitHub Actions ([`ci.yml`](.github/workflows/ci.yml))
runs the same script on each push.
