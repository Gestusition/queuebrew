# AGENTS.md: QueueBrew

## Communication and scope

- Write repository content, code comments, commit messages, issues, and pull requests in English. Agent conversations may be in Turkish.
- Keep changes focused on the request. Do not add unrelated features or claim that hardware, notifications, or deployment have been verified without evidence.
- Check the working tree before editing. Preserve existing changes, and do not commit, push, merge, or create a pull request unless requested.
- Do not run checks listed in this file unless the user explicitly requests them. Record what was and was not run.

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
| `docs/arena-validation.md` | Arena comparison procedure |
| `.github/workflows/ci.yml` | Current GitHub Actions checks and Docker image builds |

## Development

- Use Bun 1.4.2 and Docker Compose. `bun run dev` starts the web app at `http://localhost:3000` and the API at `http://localhost:8080`. `bun run dev:down` stops them.
- The student app is at `/ticket`; the staff console is at `/staff`. The browser polls for queue updates every five seconds.
- `bun run sensor:bridge` starts the Python serial bridge after its dependencies, serial port, and sensor key are configured. The bridge sends events to `POST /api/observations`.
- Read `README.md`, `.env.example`, and `.env.production.example` before changing runtime configuration. Never commit populated `.env` files, API keys, VAPID private keys, or SQLite data files.
- `bun run start:prod` uses the production Compose configuration. CI currently validates and builds images; do not describe it as deploying a running service.

## Engineering guidelines

- Keep the web app, API, serial bridge, and firmware responsibilities separate. The browser and bridge call the FastAPI service directly.
- Keep ticket position, sensor occupancy, and model predictions distinct: ticket position comes from issued tickets; occupancy requires sensor observations; predictions may be unavailable until measurements exist.
- Keep demo data in the browser. Do not write it to SQLite or use it for model training.
- Validate sensor and ticket inputs at the API boundary. Preserve staff and sensor key checks, event deduplication, and the separation of development and production credentials.
- Treat database schema changes as migrations under `services/backend/migrations/`; preserve existing SQLite data. Avoid replacing live history with generated sample data.
- For sensor changes, document thresholds, timing, pin assignments, and the physical calibration still required. Do not claim an Arduino sketch is hardware-verified from code inspection alone.
- For notification changes, distinguish a configured sender or local flow from delivery confirmed on a real device. Production Web Push requires HTTPS.

## Verification reference

Run only checks relevant to the requested change, and only when the user asks for checks. The current CI workflow includes:

| Area | Command or check |
| --- | --- |
| Web | From `apps/web`: `bun install --frozen-lockfile`, `bunx tsc --noEmit`, `bun run build` |
| Backend | Ruff check and format check using `services/backend/ruff.toml`; Python syntax and import checks |
| Dependencies | Bun audit and `pip-audit` in CI; the Bun audit step is currently non-blocking |
| Containers | CI builds the API and web Docker images without publishing them |

The repository currently has no committed automated test suite. For behavior changes, describe the manual flow checked and any remaining real-device, sensor, or Arena validation. Keep local results separate from GitHub Actions results.

## Commits and pull requests

- Use concise Conventional Commit subjects such as `feat: add ticket status view` or `docs: clarify sensor setup`.
- Follow `.github/PULL_REQUEST_TEMPLATE.md`. Mark only applicable type, scope, and verification items; explain skipped checks and material validation gaps.
- Describe effects on SQLite data, API keys, network origins, sensor input, and notification delivery in the Security and Privacy section. Use `No impact.` when appropriate.
- Include screenshots for visible UI changes and note whether they show demo or live data.
- When using `gh` to create a pull request, write the completed description to a file and pass it with `--body-file`.
