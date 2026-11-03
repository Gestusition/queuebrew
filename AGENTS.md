# AGENTS.md: QueueBrew

## Communication and scope

- Write repository content, code comments, commit messages, issues, and pull requests in English. Agent conversations may be in Turkish.
- Keep changes focused on the request. Do not add unrelated features or claim that hardware, notifications, or deployment have been verified without evidence.
- Check the working tree before editing. Preserve existing changes, and do not commit, push, merge, or create a pull request unless requested.
- Use short, descriptive branch names without `codex` in the name.
- Run checks relevant to the requested change. Record what was and was not run.

## Project overview

QueueBrew is a cafeteria queue and staffing project. Two HC-SR04 sensors and an Arduino Nano detect directional crossings. A Python serial bridge sends events to a FastAPI service, which stores observations and tickets in SQLite. The Next.js app shows live queue status, student tickets, staff controls, wait estimates, staffing recommendations, and historical occupancy. The backend also handles Web Push turn alerts and Pushover occupancy alerts.

## Repository map

| Path | Responsibility |
| --- | --- |
| `apps/web/app/page.tsx` | Dashboard, queue patterns, model health, and settings |
| `apps/web/app/ticket/page.tsx` | Student ticket flow and turn-notification opt-in |
| `apps/web/app/staff/page.tsx` | Staff queue, call, and complete actions |
| `services/backend/app.py` | FastAPI startup, retraining loop, and prediction routes |
| `services/backend/observations.py` | Sensor observations and dashboard data |
| `services/backend/tickets.py` | Ticket lifecycle and staff API |
| `services/backend/model.py`, `services/backend/queue_model.py` | Wait prediction and capacity planning |
| `services/backend/notifications.py` | Web Push subscriptions and Pushover alerts |
| `services/backend/database.py`, `services/backend/migrations/` | SQLite connection and schema migrations |
| `hardware/arduino/queuebrew_counter/` | Two-sensor directional counter firmware |
| `hardware/bridge/bridge.py` | USB serial to FastAPI event bridge |
| `hardware/bridge/dev.py` | Host bridge reload supervisor and process cleanup |
| `hardware/bridge/test_bridge.py`, `hardware/bridge/test_dev.py` | Bridge connection and reload unit tests |
| `scripts/develop.py` | Unified Docker Compose Watch and host bridge launcher |
| `apps/web/lib/api.ts`, `apps/web/public/sw.js` | Browser API client and push service worker |
| `apps/web/playwright.config.ts`, `apps/web/e2e/` | Isolated API/browser journeys, route coverage, and accessibility checks |
| `compose.yaml`, `compose.dev.yaml`, `compose.production.yaml` | Base services, development Watch, and production overrides |
| `docs/arena-validation.md` | Arena comparison procedure |
| `.github/workflows/ci.yml` | Current GitHub Actions checks and Docker image builds |

## Development

- Use Bun 1.4.2, Python 3.12 or later, and Docker Compose 2.23 or later. Install the host bridge dependency with `python -m pip install -r hardware/bridge/requirements.txt` before starting development. No root `bun install` is required; Docker installs web and API dependencies.
- Run root scripts from the repository root. `bun run dev` invokes `scripts/develop.py`, starts the web app at `http://localhost:3000` and the API at `http://localhost:8080` with Compose Watch, and starts the USB bridge on the host. Keep the launcher running; Ctrl+C closes the bridge and containers. `bun run dev:down` stops development containers without deleting the bind-mounted SQLite data.
- Compose Watch syncs web edits, syncs and restarts the API after backend edits, and rebuilds after dependency or Dockerfile changes. It also restarts the web service after `next.config.ts` changes. Bridge Python edits restart the host bridge; firmware edits still require a separate compile and upload.
- The student app is at `/ticket`; the staff console is at `/staff` and loads the queue automatically without a login. The browser polls for queue updates every five seconds.
- `bun run sensor:bridge` starts a standalone serial bridge; `bun run sensor:bridge:dev` adds Python source reload. Do not start a second bridge alongside `bun run dev` or another process using the same serial port. Without a card, the bridge waits for a connection; it selects a single recognized USB port automatically. Set `SERIAL_PORT` for an unrecognized port or multiple candidates. The bridge sends events to `POST /api/observations`.
- The host bridge reads process environment variables, not Compose `.env` files. Export `QUEUEBREW_API_URL`, `SERIAL_PORT`, and `SERIAL_BAUD` as needed. Staff actions and sensor ingestion do not require API keys.
- Read `README.md`, `.env.example`, and `.env.production.example` before changing runtime configuration. Never commit populated `.env` files, API keys, VAPID private keys, or SQLite data files.
- `bun run start:prod` uses `.env.production`, `compose.yaml`, and `compose.production.yaml`; `bun run stop:prod` stops the separate `queuebrew-prod` project. Production configuration requires Pushover and VAPID settings and an HTTPS frontend origin. Staff and sensor authentication must be designed and added before public production deployment. Preserve development `data/` and production `data-production/`, or their configured `SQLITE_DATA_DIR` equivalents.
- Compose binds both services to `127.0.0.1`; remote access needs suitable ingress. `NEXT_PUBLIC_API_URL` is embedded at production build time, so changing it requires a rebuild. Keep it aligned with the API origin and `FRONTEND_ORIGIN` CORS configuration.
- CI validates and builds images with `push: false`; it neither publishes images nor deploys a running service. Inspect the actual workflow before describing CI behavior.

## Engineering guidelines

- Keep the web app, API, serial bridge, and firmware responsibilities separate. The browser and bridge call the FastAPI service directly.
- Keep ticket position, sensor occupancy, and model predictions distinct: ticket position comes from issued tickets; occupancy requires sensor observations; predictions may be unavailable until measurements exist.
- Keep demo data in the browser. Do not write it to SQLite or use it for model training.
- Validate sensor and ticket inputs at the API boundary. Preserve event deduplication and ticket transition checks. Staff actions and sensor ingestion currently have no authentication; add it before public production deployment.
- Treat database schema changes as migrations under `services/backend/migrations/`; preserve existing SQLite data. Avoid replacing live history with generated sample data.
- For sensor changes, document thresholds, timing, pin assignments, and the physical calibration still required. Do not claim an Arduino sketch is hardware-verified from code inspection alone.
- Preserve event IDs across bridge retries. The bridge has bounded retries and no durable offline queue; API deduplication does not recover skipped events. Serial reconnects may reset the board, so physical directional counts need rechecking after reconnects or uploads.
- For notification changes, distinguish a configured sender or local flow from delivery confirmed on a real device. Production Web Push requires HTTPS.

## Verification reference

Run local checks relevant to the requested change. Creating a PR or pushing to `main` triggers the configured GitHub Actions workflow; keep its observed results separate from local checks. `.github/workflows/ci.yml` runs on pushes and pull requests to `main` and includes:

| Area | Command or check |
| --- | --- |
| Web | From `apps/web`: `bun install --frozen-lockfile`, `bunx tsc --noEmit`, `bun run build` |
| End-to-end | Install backend/web dependencies and Chromium, then run `bun run test:e2e` from `apps/web`; CI installs Chromium with `bunx playwright install --with-deps chromium` |
| Backend | Ruff check and format check using `services/backend/ruff.toml`; Python syntax and import checks |
| Serial bridge | From the repository root: `python -m unittest discover -s hardware/bridge -p "test_*.py" -v` |
| Dependencies | Bun audit and `pip-audit` in CI; the Bun audit step is currently non-blocking |
| Containers | CI builds the API and web Docker images without publishing them |

The committed Playwright suite in `apps/web/e2e/queue.spec.ts` checks API initial-state contracts, dashboard navigation and demo isolation, ticket ordering and persistence, staff transitions without a key, cancellation, sensor validation and deduplication without a key, live occupancy, mobile overflow, and ticket/staff accessibility. Bridge unit tests cover requests without an API key, connection handling, and development reload. These checks do not establish physical sensor accuracy, real notification delivery, or Arena validation.

- When changing backend routes, update behavior assertions and `coveredRoutes` in `apps/web/e2e/queue.spec.ts`; the inventory is compared with FastAPI's OpenAPI schema. For new frontend pages, update `coveredPages` and add the corresponding browser journey.
- Playwright starts its own FastAPI and Next.js processes on ports 18080 and 13000 with `reuseExistingServer: false`. It uses a temporary SQLite database and disabled external notification senders. Never point tests at development or production history.
- `apps/web/e2e/teardown.ts` removes the temporary test directory only when its parent is the system temporary directory and its name starts with `queuebrew-e2e-`. Preserve this guard when changing test setup or cleanup.
- Failure traces and screenshots are uploaded from `apps/web/test-results/` by CI. They are diagnostic artifacts, not a visual regression baseline; local test output is ignored by Git.
- For behavior changes, report the automated and manual flows actually checked, skipped checks, and any remaining device, sensor, notification, or Arena validation. Workflow configuration alone is not evidence of a passing run.

## Commits and pull requests

- Use concise Conventional Commit subjects such as `feat: add ticket status view` or `docs: clarify sensor setup`.
- Follow `.github/PULL_REQUEST_TEMPLATE.md`. Mark only applicable type, scope, and verification items; explain skipped checks and material validation gaps.
- Describe effects on SQLite data, API keys, network origins, sensor input, and notification delivery in the Security and Privacy section. Use `No impact.` when appropriate.
- Include screenshots for visible UI changes and note whether they show demo or live data.
- When using `gh` to create a pull request, write the completed description to a file and pass it with `--body-file`.
