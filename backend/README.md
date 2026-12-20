# FastAPI Project - Backend

## Requirements

* [Docker](https://www.docker.com/).
* [uv](https://docs.astral.sh/uv/) for Python package and environment management.

## Local Development

Run the backend locally and connect it to PostgreSQL in Docker Compose.

From the project root, start PostgreSQL and Mailpit:

```console
$ docker compose up -d db mailpit
```

Then, from `./backend/`, install the dependencies, prepare the database, and start the development server:

```console
$ uv sync
$ uv run bash scripts/prestart.sh
$ uv run fastapi dev
```

The API is available at `http://localhost:8000`, with automatic interactive docs at `http://localhost:8000/docs`.

## General Workflow

Run backend commands from `./backend/` with `uv run`. Make sure your editor uses the Python interpreter at `.venv/bin/python` in the project root.

Modify or add SQLModel models for data and SQL tables in `./backend/app/models.py`, API endpoints in `./backend/app/api/`, CRUD (Create, Read, Update, Delete) utils in `./backend/app/crud.py`.

## VS Code

There are already configurations in place to run the backend through the VS Code debugger, so that you can use breakpoints, pause and explore variables, etc.

The setup is also already configured so you can run the tests through the VS Code Python tests tab.

## Full Stack with Docker Compose

For an existing installation, complete the [role migration](#roles-and-products) before starting the new backend. For a fresh database, run from the project root.

```console
$ docker compose run --rm --build backend bash scripts/prestart.sh
$ docker compose watch
```

The application is available at `http://localhost:8000`.

### Docker Compose Override

The `compose.override.yml` file contains local settings for published ports, source synchronization, automatic image rebuilds, and backend reloads. Docker Compose applies it automatically when you run `docker compose` without an explicit file list.

To open a shell in the backend container:

```console
$ docker compose exec backend bash
```

### Roles and products

The role migration replaces `is_superuser`. Before switching versions, review historical signups, disable unauthorized accounts and verify that at least one active administrator will remain. Both roles can read product costs. Stop all writers and verify a restorable backup before upgrading. Keep the old API offline after the migration.

With the Compose database running, use these commands from the project root. The read-only mount supplies the current migration and application files even if the local image predates the changes.

```sh
docker compose stop worker backend
docker compose run --rm --no-deps -v ./backend:/tmp/checkout:ro -w /tmp/checkout backend sh -ec 'python -m alembic upgrade head && python -m app.initial_data && python -m alembic check'
```

Rebuild the backend image before serving requests with `docker compose up -d --build backend worker`. Coordinate the frontend switch to `role` and verify `GET /api/v1/users/me` before opening access. Downgrading to `bcc6a107aa29` drops all products. Downgrading further to `fe56fa70289e` reconstructs the legacy flag from each current role. See the [migration plan](../docs/schema.md).

### Selection and price comparison

For an existing database at `e604155d1b6e`, verify a restorable backup and schedule the product index build during low traffic. Run each command from the project root after the previous one succeeds. The API and worker share the rebuilt image.

```sh
docker compose build backend
docker compose stop worker backend
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && alembic check'
docker compose up -d --wait backend worker
```

The database service must be running. The revisions are `de35d9679019` (selection) and `b268672fd01a` (comparison). Before downgrading, stop the API and worker and back up both modules. Downgrading to `e604155d1b6e` removes all seven tables and the product lookup index. Imported products remain in the catalog. Reinstalling the schema does not recover task history, import links or prices.

Manual requests enqueue durable jobs and return HTTP 202. Poll the run ID using the [API contract](../docs/api.md). One comparison refresh covers all enabled targets for one product. The worker recovers jobs running for over five minutes, schedules due tasks and processes the oldest available job from each queue. It sleeps one second between idle rounds. Running several workers is supported.

For local development, run `uv run python -m app.worker` in a second terminal under `backend/` after migration. Use `uv run python -m app.worker --once` for a single round, or `docker compose run --rm --no-deps worker python -m app.worker --once` from the project root with the built image.

#### Data sources

The default `mock` provider uses deterministic samples. Use an isolated database for demos because selection deduplication spans all tasks and sources. Configure authorized services in the root `.env` using the blank placeholders in [the example](../.env.example). Compose passes upstream credentials only to the worker.

| Source | Server configuration | Request |
| --- | --- | --- |
| Selection | `SELECTION_API_BASE_URL`, `SELECTION_API_KEY`. Set the task provider to `real`. | `GET /hot-products` with `limit` and optional `category` |
| Comparison | `COMPARISON_API_BASE_URL`, `COMPARISON_API_KEY`. Set `COMPARISON_PROVIDER=real` for the API and worker. | `GET /quote` with `platform` and `external_sku` |

Both adapters append the path to the configured HTTPS base URL, send a Bearer token, disable redirects and use a 10-second HTTP timeout. Missing configuration or upstream errors produce failed results without a mock fallback. Quotes must match the configured SKU and platform, use CNY and supply a positive `unit_price`. A boolean `spec_changed` flag set to true rejects a changed specification. Recreate the API and worker with `docker compose up -d --wait backend worker` after changing settings.

### Reviews and automated listing

The [review migration](app/alembic/versions/b6e22dc37710_add_reviews.py) follows `b268672fd01a`. It assigns version 1 to existing products and queues only those awaiting review. The [listing migration](app/alembic/versions/33d5ee994f09_add_listing.py) creates empty task and attempt tables. Existing listings remain untouched. Coordinate the client rollout with the [new review API](../docs/api.md#模块-4--人工审核闭环). Direct approval via the status endpoint and direct relisting after delisting are disabled.

In the project root, build the shared image, stop writers and verify a restorable backup of the running database before the migration. Run each command only after the preceding step succeeds.

```sh
docker compose config --quiet
docker compose build backend
docker compose stop worker backend
# Back up the database and verify the backup before continuing.
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && alembic check && alembic current'
docker compose up -d --wait backend worker
docker compose ps backend worker
```

Both roles can submit approved products to `POST /api/v1/listing/tasks/`. Keep one UUID `Idempotency-Key` per batch and reuse it on network retries. Poll each task for its current status. For a failed task, send its latest `failed_attempt_no` to the [retry endpoint](../docs/api.md#任务执行日志与一键重试). An unknown outcome keeps the product locked for publishing and editing. Retrying that task checks the original platform key before any further publish call.

The API freezes `LISTING_PROVIDER` on submission. The default `mock` uses a bounded process-local receipt cache and deterministic IDs derived from the platform and product UUID. It makes no network requests. The worker processes at most one listing per round alongside selection and comparison. It marks attempts running longer than five minutes as failed with an unknown outcome.

To enable `real`, first register an authorized platform factory in [REAL_ADAPTERS](app/listing_adapters.py). Each adapter must implement asynchronous `publish` and `lookup`, use the task UUID as the idempotency key across retries and reuse the product UUID as the merchant SKU. Both operations have a 10-second deadline. Only return `LookupStatus.ABSENT` after confirming there is no published product for that key and no request in flight. Supply endpoints and credentials exclusively to the worker. Unregistered platforms fail without a mock fallback. Define how to confirm remote delisting before enabling live publication. The manual delist action only updates local status.

Before rolling back, stop submissions, drain active work, reconcile uncertain outcomes and stop all writers. Back up the task and audit history, product versions and platform mappings. Downgrade to `b6e22dc37710` first. Pending or uncertain tasks block this step. Resolve rejected products before downgrading to `b268672fd01a`. A downgrade removes history and cannot undo remote publication.

When restoring history into a re-upgraded schema, restore `review_records`, then `listing_tasks`, then `listing_attempts` in separate data-only restore steps. Multiple table filters in a single `pg_restore` invocation do not guarantee foreign key order. Verify platform mappings and batch keys. If product versions were removed, set each existing product version to one more than the maximum of its backed-up version, reviewed versions and approved listing versions. Synchronize pending queue versions before restarting writers. See the [recovery procedure](../docs/schema.md#模块-45-的迁移与回退).

### RPA, orders and inventory

The [RPA revision](app/alembic/versions/ff925444a3fc_add_rpa.py) follows `33d5ee994f09`. The [inventory revision](app/alembic/versions/4a76912d1202_add_orders_and_inventory.py) precedes the [support revision](app/alembic/versions/a71c6d5f6cbe_add_support.py). The dashboard reads existing tables. See the [migration and recovery plan](../docs/schema.md#模块-89-的迁移与回退) before upgrading to `a71c6d5f6cbe`. Existing products start with zero available units and a disabled threshold. Import or count physical stock before taking orders. See the [API examples](../docs/api.md#模块-6--影刀-rpa-自动化对接) for payloads and role permissions.

From the project root, stop new client submissions and let active attempts finish. Run each step only after the previous one succeeds. The worker shares the backend image. Back up the database and any existing export volume while writes are stopped. Verify the backups before upgrading.

```sh
docker compose config --quiet
docker compose build backend
docker compose up -d --wait db
docker compose stop worker backend
# Complete and verify backups here.
docker compose run --rm --no-deps backend sh -ec 'alembic upgrade head && alembic check && alembic current'
docker compose up -d --no-deps --force-recreate --wait backend worker
docker compose ps backend worker
```

For an offline demonstration, leave `RPA_EXECUTOR=mock` and submit a task with a UUID `Idempotency-Key`. A running worker processes the queue. With the continuous worker stopped, use `docker compose run --rm --no-deps worker python -m app.worker --once` to process one round of all queues. Poll the task and download a successful sales report with the user's JWT. The mock uses fixed UTC samples on 2026-12-01 and 2026-12-20. Real sales reports group paid, shipped and completed orders by UTC payment date, inclusive of both filter dates. Compose shares the private `rpa-exports` volume between the services. Native runs use `RPA_EXPORT_ROOT` relative to the backend working directory unless an absolute path is configured.

For Yingdao, use an administrator JWT to call `POST /api/v1/rpa/tokens` with `{}` or specific `scopes` and an optional timezone-aware `expires_at`. Store the returned `token` in the client's secret store immediately. List metadata with `GET /api/v1/rpa/tokens`. Rotate by posting `{"rotate_token_id":"<token_id>"}` to the same endpoint. Omitted scopes and expiry are inherited. Revoke with `DELETE /api/v1/rpa/tokens/{token_id}`.

Set `RPA_EXECUTOR=yingdao` and `RPA_CLIENT_URL` to the authorized client's HTTP(S) address, then recreate both services. The client polls the API. The address is checked for configuration readiness and the server never pushes credentials to it. Active tokens must cover both `pull` and `callback`, together or separately. Each signed request needs a fresh nonce and Unix timestamp within 300 seconds. Use the exact API path, original body bytes and hexadecimal digests per the [signing protocol](../docs/api.md#影刀拉取回执和重试示例). Running callbacks renew the lease (`RPA_LEASE_SECONDS`, default 300). Reuse the task ID for external deduplication across retries. A retry of the same receipt uses the same callback UUID with a fresh signature and nonce.

Before rollback, export all histories and reconcile orders, stock and external outcomes. With writes stopped, downgrade to `ff925444a3fc` first. Pending, paid or shipped orders and open or acknowledged alerts block this step. Downgrade to `33d5ee994f09` only after revoking all RPA tokens and confirming outstanding attempts. Downgrades discard module data. Restore a verified database backup and its matching report files together, then reconcile balances and external operations before enabling writes.

### Create an example operator

On an empty user table, initialization creates one active administrator from `FIRST_SUPERUSER` and `FIRST_SUPERUSER_PASSWORD`. On subsequent starts it preserves existing roles and emails. Public signup is disabled. Use an administrator's token to create accounts through `POST /api/v1/users/`. If omitted, `role` defaults to `operator`.

This PowerShell example prompts for the administrator credentials and a separate operator password. Run it against the local development API with Mailpit running. Use an unused email address.

```powershell
& {
    $api = 'http://localhost:8000/api/v1'
    $admin = Get-Credential -Message 'Enter the administrator email and password'
    $token = Invoke-RestMethod -Method Post -Uri "$api/login/access-token" -Body @{
        username = $admin.UserName
        password = $admin.GetNetworkCredential().Password
    }
    $operator = Get-Credential -UserName 'operator@example.com' -Message 'Set an operator password (8–128 characters)'
    $body = @{
        email = $operator.UserName
        password = $operator.GetNetworkCredential().Password
        role = 'operator'
    } | ConvertTo-Json
    $headers = @{ Authorization = "Bearer $($token.access_token)" }
    Invoke-RestMethod -Method Post -Uri "$api/users/" -Headers $headers -ContentType 'application/json' -Body $body
}
```

## Backend Tests

To test the backend from the `backend` directory, run:

```console
$ uv run bash scripts/test.sh
```

The tests run with Pytest. Modify existing tests or add new ones in `./backend/tests/`.

If you use GitHub Actions, the tests will run automatically.

### Test a Running Stack

The Compose image omits `tests/`. With the development database running, mount the backend checkout read-only from the repository root.

```bash
docker compose run --rm --no-deps -e FASTAPI_ENV=development -e PYTHONDONTWRITEBYTECODE=1 -v ./backend:/tmp/checkout:ro -w /tmp/checkout backend python -m pytest -p no:cacheprovider -q tests/
```

Pytest creates randomly named PostgreSQL databases, runs Alembic and drops only those databases during cleanup. The test database user needs `CREATEDB` and permission to install `uuid-ossp`. The Compose development user supports both. Append `-x` to stop on the first failure.

### Test Coverage

The local `scripts/test.sh` command generates `htmlcov/index.html`. Open it in your browser to inspect the test coverage.

## Migrations

Make sure you create a revision of your models and upgrade the database with that revision every time you change them. From the `backend` directory, use `uv` to run Alembic against the PostgreSQL container:

* Alembic is already configured to import your SQLModel models from `./backend/app/models.py`.

* After changing a model (for example, adding a column), create a revision:

```console
$ uv run alembic revision --autogenerate -m "Add column last_name to User model"
```

* Commit to the git repository the files generated in the alembic directory.

* After creating the revision, run the migration in the database (this is what will actually change the database):

```console
$ uv run alembic upgrade head
```

If you don't want to use migrations at all, uncomment the lines in the file at `./backend/app/core/db.py` that end in:

```python
SQLModel.metadata.create_all(engine)
```

and comment the line in the file `scripts/prestart.sh` that contains:

```console
$ alembic upgrade head
```

If you don't want to start with the default models and want to remove them / modify them, from the beginning, without having any previous revision, you can remove the revision files (`.py` Python files) under `./backend/app/alembic/versions/`. And then create a first migration as described above.

## Email Templates

The email templates are written with [React Email](https://react.email) in `./packages/react-email/`. The `emails` directory holds one component per email and the `ui` directory holds the shared components (layout, heading, button, link, callout).

The rendered HTML in `./backend/app/email-templates/` is generated from those components. It is what the application sends and should not be edited by hand.

To preview the emails while editing them, start the dev server from the root of the project:

```console
$ bun run email:dev
```

Values coming from the backend are declared as Jinja placeholders in the component props, for example `username = "{{ username }}"`. The context for each email is built in `generate_*_email()` in `./backend/app/utils.py`, so a new placeholder needs to be added there too.

Once you are done, regenerate the templates used by the application:

```console
$ bun run email:export
```
