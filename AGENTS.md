# AGENTS.md: QueueBrew

## Communication and scope

- Write repository content, code comments, commit messages, issues, and pull requests in English. Agent conversations may be in Turkish.
- Keep changes focused on the request. Do not add unrelated features or claim that hardware, notifications, sign-in, or deployment have been verified without evidence.
- Check the working tree before editing. Preserve existing changes, and do not commit, push, merge, or create a pull request unless requested.
- Use short, descriptive branch names without `codex` in the name.
- Run checks relevant to the requested change. Record what was and was not run.

## Project overview

QueueBrew is a cafeteria queue and staffing project. Two HC-SR04 sensors and an Arduino Nano detect directional crossings. A Python serial bridge sends events to a FastAPI service, which stores observations, register payments, users, and settings in SQLite. Two Next.js apps share one API: the staff console (port 3000), where staff press Payment done at the only register, and the admin app (3001), which contains everything including the dashboard, cafeteria profile, roles, and simulation controls. Every app requires Google sign-in. Payments matched first in, first out to entrance counts give the measured waits and service times the model trains on. A runtime simulation mode feeds the stack from a virtual circuit instead of the USB card. The backend also sends Pushover occupancy alerts.

## Repository map

| Path | Responsibility |
| --- | --- |
| `apps/staff/`, `apps/admin/` | Next.js surfaces on ports 3000 and 3001; each proxies `/api/*` to FastAPI |
| `apps/admin/app/page.tsx`, `apps/admin/app/settings.tsx` | Dashboard, patterns, model health, and settings (demo, profile editor, roles, simulation) |
| `apps/Dockerfile` | Shared workspace image; the `APP` build argument selects the surface |
| `packages/shared/src/` | Staff console, sign-in gate, header, API helpers, and profile types |
| `services/backend/app.py` | FastAPI startup, background loops, config, and prediction routes |
| `services/backend/auth.py` | Google redirect and device sign-in, test sign-in, sessions, roles, sensor token |
| `services/backend/ratelimit.py` | Per-minute request limits for sign-in, staff, admin, and heavy read routes |
| `services/backend/cafeteria.py`, `services/backend/cafeteria.default.json` | Editable cafeteria profile and its defaults |
| `services/backend/simulation.py`, `services/backend/clock.py` | Simulated clock and controls; application clock |
| `services/backend/observations.py` | Sensor observations and dashboard data |
| `services/backend/payments.py` | Register payments, undo, today's summary, simulated payments, and FIFO wait derivation |
| `services/backend/model.py`, `services/backend/queue_model.py` | Wait prediction and capacity planning |
| `services/backend/notifications.py` | Pushover occupancy alerts |
| `services/backend/database.py`, `services/backend/migrations/` | SQLite connection and schema migrations |
| `hardware/arduino/queuebrew_counter/` | Two-sensor directional counter firmware; settings in `config.h` |
| `hardware/bridge/bridge.py` | USB serial (or `--simulate` virtual circuit) to FastAPI event bridge |
| `hardware/bridge/virtual_circuit.py` | Discrete-event virtual counter used in simulation mode |
| `hardware/bridge/dev.py` | Host bridge reload supervisor and process cleanup |
| `hardware/bridge/test_*.py` | Bridge connection, reload, and virtual circuit unit tests |
| `scripts/develop.py` | Unified Docker Compose Watch and host bridge launcher (`--lan`, `--simulate`) |
| `packages/shared/src/api.ts` | Same-origin API helpers |
| `tests/e2e/` | Isolated API/browser journeys across the three apps, route and page coverage, and accessibility checks |
| `compose.yaml`, `compose.dev.yaml`, `compose.production.yaml` | Base services, development Watch, and production overrides |
| `docs/arena-validation.md` | Arena comparison procedure |
| `.github/workflows/ci.yml` | Current GitHub Actions checks and Docker image builds |

## Development

- Use Bun 1.4.2, Python 3.12 or later, and Docker Compose 2.23 or later. Install the host bridge dependency with `python -m pip install -r hardware/bridge/requirements.txt` before starting development. The launcher needs no root `bun install`; local type checks, builds, and tests use the root Bun workspace (`bun install --frozen-lockfile`).
- Run root scripts from the repository root. `bun run dev` invokes `scripts/develop.py`, starts the staff and admin apps on ports 3000 and 3001 and the API on 8080 with Compose Watch, and starts the USB bridge on the host. `bun run dev:lan` also publishes the apps on the local network for phones. The launcher also runs the virtual circuit, which idles until an admin turns on simulation mode in Admin settings. Keep the launcher running; Ctrl+C closes the bridge and containers. `bun run dev:down` stops development containers without deleting data.
- Compose Watch syncs app and `packages/shared/src` edits, syncs and restarts the API after backend edits, and rebuilds after dependency or Dockerfile changes. Bridge Python edits restart the host bridge; firmware edits still require a separate compile and upload.
- Every app requires Google sign-in; the sign-in page offers nothing else. `AUTH_DEV_LOGIN` exposes an email sign-in endpoint for automated tests only (off by default, refused in production). `ADMIN_EMAILS` seeds the first admins on startup; roles, including admin accounts, are then managed in Admin settings. The sign-in page must not call any external auth service other than Google through this API. Staff use the staff app and admins the admin app, which also serves `/staff`. The `student` role remains for new accounts but grants no surface. Browsers poll every `NEXT_PUBLIC_POLL_INTERVAL_MS` (five seconds by default).
- `bun run sensor:bridge` starts a standalone serial bridge; `bun run sensor:bridge:dev` adds Python source reload; `bun run sensor:simulate` runs only the virtual circuit. Do not start a second bridge alongside `bun run dev` or another process using the same serial port. Without a card, the bridge waits for a connection and selects a single recognized USB port automatically. Set `SERIAL_PORT` for an unrecognized port or multiple candidates. The bridge sends events to `POST /api/observations` with `X-Sensor-Token` when `SENSOR_TOKEN` is set.
- `bun run dev` loads the root `.env` for the host bridge; process variables take precedence. A standalone bridge reads only process variables (`QUEUEBREW_API_URL`, `SENSOR_TOKEN`, `SERIAL_PORT`, `SERIAL_BAUD`).
- Read `README.md`, `.env.example`, and `.env.production.example` before changing runtime configuration. Never commit populated `.env` files, OAuth client secrets, sensor tokens, or SQLite data files.
- `bun run start:prod` uses `.env.production`, `compose.yaml`, and `compose.production.yaml`; `bun run stop:prod` stops the separate `queuebrew-prod` project. Production requires a Google OAuth client, `ADMIN_EMAILS`, `PUBLIC_ORIGINS`, a `SENSOR_TOKEN` of at least 24 characters, Pushover settings, and an HTTPS frontend origin, and refuses development sign-in. Preserve `data/` and `data-production/`, or their configured equivalents.
- Compose binds every service to `127.0.0.1` unless LAN mode sets `BIND_HOST`. Browsers reach FastAPI through each app's `/api` rewrite to `API_INTERNAL_URL`, so there is no public API URL. Google rejects LAN IP redirect URIs, so phones on the LAN sign in with the device flow.
- CI validates and builds images with `push: false`; it neither publishes images nor deploys a running service. Inspect the actual workflow before describing CI behavior.

## Engineering guidelines

- Keep the web apps, API, serial bridge, and firmware responsibilities separate. Shared UI and helpers belong in `packages/shared`. Browsers call FastAPI through their own origin's `/api` proxy; the bridge calls it directly.
- Enforce access in FastAPI, not only in the UI: apply `require_user`, `require_staff`, `require_admin`, or `require_sensor` from `auth.py` to every new route.
- Rate-limit new sign-in, write, and expensive read routes with the scopes in `services/backend/ratelimit.py`. Never limit the sensor bridge or virtual circuit routes; simulation mode can post many events per second.
- Keep cafeteria-specific values in the cafeteria profile and operational limits in environment variables; do not hardcode hours, thresholds, menu categories, or station data.
- Keep payments, sensor occupancy, and model predictions distinct: payments come from staff presses (or the virtual circuit); occupancy requires sensor observations and restarts each local day; measured waits come from payments matched FIFO to entrance counts; predictions may be unavailable until measurements exist.
- Keep demo data in the browser. Do not write it to SQLite or use it for model training. Simulation mode is a runtime switch stored in `settings`: observations carry `source` ('sensor' or 'simulation') and payments carry `mode`, and every read filters on the active mode. `recordedAt` is accepted only from the virtual circuit.
- Validate sensor and payment inputs at the API boundary. Preserve event deduplication for observations and payments, the party size limit, and the rule that staff undo only their own recent payment.
- Treat database schema changes as migrations under `services/backend/migrations/`; preserve existing SQLite data. Avoid replacing live history with generated sample data.
- For sensor changes, document thresholds, timing, pin assignments, and the physical calibration still required. Do not claim an Arduino sketch is hardware-verified from code inspection alone.
- Preserve event IDs across bridge retries. The bridge has bounded retries and no durable offline queue; API deduplication does not recover skipped events. Serial reconnects may reset the board, so physical directional counts need rechecking after reconnects or uploads.
- For notification and sign-in changes, distinguish a configured sender or client from delivery or sign-in confirmed with a real device or account.
- Do not use em dashes or icons wrapped in colored boxes or circles in the UI.

## Verification reference

Run local checks relevant to the requested change. Creating a PR or pushing to `main` triggers the configured GitHub Actions workflow; keep its observed results separate from local checks. `.github/workflows/ci.yml` runs on pushes and pull requests to `main` and includes:

| Area | Command or check |
| --- | --- |
| Web | From the repository root: `bun install --frozen-lockfile`, `bun run typecheck`, `bun run build` |
| End-to-end | Install backend/web dependencies and Chromium, then run `bun run test` from `tests/e2e`; CI installs Chromium with `bunx playwright install --with-deps chromium` |
| Backend | Ruff check and format check using `services/backend/ruff.toml`; Python syntax and import checks |
| Serial bridge | From the repository root: `python -m unittest discover -s hardware/bridge -p "test_*.py" -v` |
| Dependencies | Bun audit and `pip-audit` in CI; the Bun audit step is currently non-blocking |
| Containers | CI builds the API image and the staff and admin images without publishing them |

The committed Playwright suite in `tests/e2e/queue.spec.ts` checks API access rules and initial-state contracts, sign-in gates and role refusals, admin navigation and demo isolation, the Payment done journey with a group payment, undo, and deduplication, waits derived from payments in simulation mode, sensor token checks and deduplication, live occupancy, profile editing and role management, rate limits, mobile overflow, and accessibility of the sign-in, staff, and admin settings pages. Bridge unit tests cover connection handling, development reload, and the virtual circuit. These checks do not establish Google sign-in with real accounts, physical sensor accuracy, real notification delivery, or Arena validation.

- When changing backend routes, update behavior assertions and `coveredRoutes` in `tests/e2e/queue.spec.ts`; the inventory is compared with FastAPI's OpenAPI schema. For new frontend pages, update that app's `coveredPages` entry and add the corresponding browser journey.
- Playwright starts its own FastAPI process on port 18080 and the two Next.js apps on 13000 and 13001 with `reuseExistingServer: false`. It uses a temporary SQLite database, development sign-in, a test sensor token, and disabled external notification senders. Never point tests at development or production history.
- `tests/e2e/teardown.ts` removes the temporary test directory only when its parent is the system temporary directory and its name starts with `queuebrew-e2e-`. Preserve this guard when changing test setup or cleanup.
- Failure traces and screenshots are uploaded from `tests/e2e/test-results/` by CI. They are diagnostic artifacts, not a visual regression baseline; local test output is ignored by Git.
- For behavior changes, report the automated and manual flows actually checked, skipped checks, and any remaining device, sensor, sign-in, notification, or Arena validation. Workflow configuration alone is not evidence of a passing run.

## Commits and pull requests

- Use concise Conventional Commit subjects such as `feat: add register summary` or `docs: clarify sensor setup`.
- Follow `.github/PULL_REQUEST_TEMPLATE.md`. Mark only applicable type, scope, and verification items; explain skipped checks and material validation gaps.
- Describe effects on SQLite data, sign-in and roles, sensor tokens, network origins, sensor input, and notification delivery in the Security and Privacy section. Use `No impact.` when appropriate.
- Include screenshots for visible UI changes and note whether they show demo, simulation, or live data.
- When using `gh` to create a pull request, write the completed description to a file and pass it with `--body-file`.
