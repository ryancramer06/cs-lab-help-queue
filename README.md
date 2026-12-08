# CS Lab Help Queue

A full-stack web application inspired by my experience as a computer science
teaching assistant. Students describe where they are stuck and follow their
place in line; TAs coordinate help, avoid duplicate claims, and track recurring
issues across assignments.

**[Live demo](https://cs-lab-help-queue.onrender.com/)** ·
[TA workspace](https://cs-lab-help-queue.onrender.com/ta) ·
[Analytics](https://cs-lab-help-queue.onrender.com/analytics) ·
[API docs](https://cs-lab-help-queue.onrender.com/docs)

The deployed demo contains 85 fictional requests and is read-only. Run the app
locally to submit, claim, start, and resolve requests. On Render's free plan,
the first visit after inactivity may take about a minute to load.

**Explore in two minutes:** Browse the student queue and track a visible request
by its ID. Open the TA workspace, choose **Resolved history**, and filter by
assignment or issue category. Visit analytics for wait times, resolution times,
and daily request activity.

[Screenshots](#screenshots) · [Technical details](#stack-and-design) ·
[Local setup](#local-setup) · [Tests](#tests) · [Deployment](#deployment-render-and-neon)

## Features

- Student submission form, queue position, status tracking, and tab reload restoration.
- TA claiming, start/resolve actions, assignment/category/status filters, and resolved history.
- Wait times, resolution times, issue breakdowns, assignment counts, and daily activity.
- Responsive layouts, keyboard navigation, accessible chart data, and connection-error recovery.
- Server-enforced read-only demo mode with fictional sample data.

## Screenshots

Captured from the deployed read-only demo with fictional information.

![Student queue](screenshots/student-queue.jpg)

<details>
<summary>TA workspace and analytics</summary>

![TA workspace](screenshots/ta-workspace.jpg)
![Analytics dashboard](screenshots/analytics.jpg)

</details>

## Stack and design

Python 3.12, FastAPI, PostgreSQL, SQLAlchemy, Alembic, HTML/CSS, vanilla
JavaScript, and Pytest. Node.js runs frontend tests; there is no npm dependency
or frontend build step.

FastAPI serves the pages and REST API from one origin. Each API request uses a
SQLAlchemy session; writes commit before returning success. PostgreSQL stores
request details, status, TA assignment, and creation/claim/start/resolution
timestamps in `help_requests`. Alembic manages the schema.

A request moves from `pending` to `in_progress` to `resolved`. Claiming assigns a
pending request without removing it from the waiting queue. Conditional SQL
updates prevent duplicate claims and invalid transitions. Queue rows and totals,
tracking status and position, and analytics aggregates each use a consistent
SQL statement snapshot.

### Engineering highlights

- **Concurrent TA actions:** [Conditional database updates](app/requests.py)
  allow only one TA to claim an unassigned request. Competing claims return HTTP
  409; [concurrency tests](tests/test_concurrency.py) exercise simultaneous HTTP
  requests with separate connections, duplicate transitions, and rollback.
- **Consistent analytics:** [PostgreSQL aggregates](app/analytics.py) calculate
  totals, breakdowns, and durations in one statement. Incomplete time intervals
  are excluded from averages, and activity dates use UTC.
- **Recoverable interface:** The [vanilla JavaScript views](app/static/)
  poll while visible, preserve previous results during failures, and reject
  stale responses. Write requests are never automatically retried after an
  uncertain outcome.
- **Repeatable deployment:** [Alembic migrations](migrations/),
  [automated checks](.github/workflows/tests.yml), and the
  [demo startup script](scripts/start_demo.py) prepare the database and preserve
  existing sample records across deployments.

### API overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/requests` | Submit a validated help request |
| `GET` | `/api/requests` | Paginated queue; filter by assignment, issue category, or status |
| `GET` | `/api/requests/{id}/tracking` | Request details and queue position from one snapshot |
| `POST` | `/api/requests/{id}/claim` | Assign an unclaimed request to a TA |
| `POST` | `/api/requests/{id}/start` | Begin helping the assigned student |
| `POST` | `/api/requests/{id}/resolve` | Resolve an in-progress request |
| `GET` | `/api/analytics` | Totals, durations, breakdowns, and 14 days of activity |
| `GET` | `/health/ready` | Check application and database readiness |

The [generated API documentation](https://cs-lab-help-queue.onrender.com/docs)
includes request bodies, validation rules, and response schemas. Read endpoints
work on the public demo; write endpoints return HTTP 403 in demo mode.

## Local setup

Install Python 3.12+, PostgreSQL, and Git. In a PowerShell terminal:

```powershell
git clone https://github.com/ryancramer06/cs-lab-help-queue.git
Set-Location cs-lab-help-queue
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\setup_database.py
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload
```

The setup script prompts for the PostgreSQL administrator password, creates a
project database and restricted login, and saves generated credentials in the
ignored `.env`. Keep credentials out of Git and chat. It refuses to overwrite
an existing setup. If a project database already exists, skip that script and
configure `.env` using `.env.example` instead.

Select `.venv\Scripts\python.exe` with **Python: Select Interpreter** in VS Code.
Using the executable directly avoids changing PowerShell's activation policy.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Required `postgresql+psycopg://` connection URL; URL-encode manually entered credentials |
| `DATABASE_CONNECT_TIMEOUT` | Connection/pool checkout timeout, 1–30 seconds; default 5 |
| `DEMO_MODE` | `true` rejects all API writes; default `false` enables the local workflows |
| `PORT` | Used by the demo startup command; default 8000 |

Environment variables override `.env`. Invalid configuration prevents startup,
including connection URLs containing raw whitespace or invisible formatting.
Keep spaces in credentials or query parameters URL-encoded.

- [Student queue](http://127.0.0.1:8000/)
- [TA workspace](http://127.0.0.1:8000/ta)
- [Analytics](http://127.0.0.1:8000/analytics)
- [Interactive API documentation](http://127.0.0.1:8000/docs)
- [Readiness check](http://127.0.0.1:8000/health/ready)

Display names provide local coordination, not authentication. Use fictional
information. A deployment for real students would need authentication and
access controls beyond the portfolio demo.

## Try the workflow

1. Submit a fictional request on the student page. Note the request ID and queue position.
2. In TA view, choose a fictional TA name, claim the request, and select **Start work**.
3. Return to the student page to see the updated status; resolve the request in TA view.
4. Select **Resolved history**, then open analytics to see the updated totals and durations.

Requests are ordered by creation time and ID. Pending requests, including those
already claimed, have queue positions; in-progress and resolved requests do not.
Wait time runs from submission to work starting. Resolution time runs from work
starting to resolution. Activity dates use UTC; charts include an exact-count table.
Pages refresh while visible and preserve the last results when an update fails.

## Read-only demo

Use a separate database reserved for fictional data. Set `DEMO_MODE=true` in its
environment, then run:

```powershell
.\.venv\Scripts\python.exe -m scripts.start_demo
```

This command migrates the database, seeds 85 fictional requests if the table is
empty, and starts the server. Repeated starts preserve existing requests; it
never resets a populated table. Startup preparation is transactional and
serialized so overlapping starts cannot seed twice.

The public demo supports browsing, filters, pagination, manual request tracking,
and analytics. Submission and TA actions are disabled in the interface and
rejected with HTTP 403 by the server, including direct API calls. If the mode
lookup fails, the interface keeps write controls disabled and retries the check
on Refresh. Only the demo flag is exposed by `/api/config`.

For sample data in an interactive **local** demo, migrate an empty demo database
and run `python -m scripts.seed_demo --confirm-demo` with the project interpreter.
The generator refuses to overwrite existing requests.

## Deployment: Render and Neon

The [public demo](https://cs-lab-help-queue.onrender.com/) runs on a Free Render
web service with Neon PostgreSQL. The repository's `render.yaml` reproduces this
setup without a Docker installation.

1. Create a **Free** [Neon account](https://console.neon.tech/) and a new PostgreSQL
   project dedicated to this demo. Keep its connection string private.
2. Create a **Free** [Render account](https://dashboard.render.com/). Connect only
   `ryancramer06/cs-lab-help-queue`, then create a Blueprint from `render.yaml`.
3. In Neon's **Connect** dialog, turn connection pooling off for the direct
   connection used by startup migrations. Reveal the password and use **Copy
   snippet**; avoid masked examples and formatted text selections. When prompted
   for `DATABASE_URL`, paste that connection string into
   Render's secret environment field. Change only the leading `postgresql://`
   to `postgresql+psycopg://`; preserve credentials and SSL parameters such as
   `sslmode=require`. Do not commit this value or paste it into chat.
4. Confirm the web-service plan is **Free** and `DEMO_MODE` is `true`.
   The Blueprint pins Python 3.12.14 and starts `python -m scripts.start_demo`.
5. Deploy. Readiness checks use `/health/ready`; subsequent automatic deploys
   wait for passing GitHub checks.
6. Open the assigned Render URL. Confirm `/api/config` reports `demo_mode: true`,
   all three views load, sample requests can be tracked, history filters work,
   and API writes return 403. These checks have passed on the linked demo.

Render's Free web service sleeps after 15 minutes without inbound traffic; its
next visit can take about a minute to start. Its Free PostgreSQL database
expires after 30 days, so this configuration uses a separate Neon database.
See [Render Free limits](https://render.com/docs/free),
[Blueprint configuration](https://render.com/docs/blueprint-spec), and
[Neon connection instructions](https://neon.com/docs/connect/connect-from-any-app).
Check current plan limits before creating services; no paid plan is required by
this configuration.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q -W error
node --test tests/frontend/*.test.mjs
```

Frontend tests require Node.js 24+. PostgreSQL tests opt in through
`TEST_DATABASE_URL`, pointing to a dedicated test database whose role can
create schemas. Without it, database tests are skipped:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://test_user:replace_me@localhost:5432/test_queue'
.\.venv\Scripts\python.exe -m pytest -q -W error
Remove-Item Env:TEST_DATABASE_URL
```

Tests cover validation, filtering, positions, status transitions, simultaneous
claims/start/resolve attempts, transaction rollback, analytics calculations,
migrations, demo write protection, startup preservation, HTTP failures,
timeouts, and fail-closed mode detection. Test schemas are isolated and removed
or rolled back. [GitHub Actions](https://github.com/ryancramer06/cs-lab-help-queue/actions/workflows/tests.yml)
runs PostgreSQL 18, Python 3.12, and Node.js 24.
Page interactions and desktop/mobile layouts also receive browser checks.

## Future improvements

Possible additions include lab sessions, campus authentication, and optional
notifications. Real lab use would also need access controls and a policy for
retaining student information.

## License

[MIT](LICENSE).
