# QueueBrew

![CI](../../actions/workflows/ci.yml/badge.svg)

QueueBrew collects cafeteria arrivals and service measurements, displays the live queue, issues student tickets, predicts waiting time, and recommends staffing for busy hours.

Students use `/ticket` to take and track a ticket; cafeteria staff use `/staff` to call and complete service; the dashboard at `/` shows sensor occupancy, predictions, and staffing recommendations. Hardware is needed for measured occupancy and arrival rates, but ticketing and browser demo mode can be used without a connected counter.

## Contents

- [Run locally](#run-locally)
- [Configuration](#configuration)
- [Ticket behavior](#ticket-behavior)
- [Production run](#production-run)
- [Live data flow](#live-data-flow)
- [API reference](#api-reference)
- [Model assumptions and limits](#model-assumptions-and-limits)
- [Sensor setup](#sensor-setup)
- [Automated end-to-end checks](#automated-end-to-end-checks)
- [CI scope](#ci-scope)
- [Troubleshooting](#troubleshooting)
- [Validation still required](#validation-still-required)

## Tech stack

- **Web app:** Next.js 16, React 19, TypeScript, and Tailwind CSS 4
- **API:** Python, FastAPI, and Uvicorn
- **Data and prediction:** SQLite, scikit-learn, and M/M/c queue modeling
- **Sensor hardware:** Arduino Nano firmware with HC-SR04 sensors; Python serial bridge using pySerial
- **Notifications:** Web Push (`pywebpush`) and Pushover
- **Development and deployment:** Bun 1.4.2 and Docker Compose

## Run locally

Install Bun 1.4.2, Python 3.12 or later, and Docker Desktop with Docker Compose 2.23 or later. Install the host USB bridge dependency once with `python -m pip install -r hardware/bridge/requirements.txt`. Start Docker Desktop, then run from the repository root:

```bash
bun run dev
```

Run all root commands from the cloned repository directory. No root `bun install` is required for the development launcher; Docker builds install the app and API dependencies. Python runs the USB bridge on the host even when no hardware is connected.

Keep this command running while developing. Compose Watch syncs web edits into the container so Next.js can update the open page, restarts the API after backend edits, and rebuilds containers after dependency changes. When upgrading from the previous development command, run `bun run dev:down` and start `bun run dev` once to activate Watch. The development override is not used by `bun run start:prod`.

The same command also starts the USB sensor bridge on the host and reloads it after Python edits. With no card attached it prints `No card detected. Waiting to plug in...` once and checks silently for a connection. A single Arduino-compatible USB port is selected automatically; set `SERIAL_PORT` if the port is not recognized or multiple candidates exist. USB adapter identification is not proof of the board model. Plugging in or unplugging a card does not stop the web app or API. Stop the development command with Ctrl+C to close the bridge and containers; SQLite data is preserved.

This starts the Next.js app and one FastAPI backend on port 8080. FastAPI creates and migrates the single SQLite file at `data/queuebrew.sqlite3`. Open [http://localhost:3000](http://localhost:3000). A new database starts empty; existing data stays in the SQLite file between restarts. To present sample data, open **Settings → Enable demo mode**. Sample data is generated in the browser and never written to SQLite or sent to the model.

The student ticket app is at [http://localhost:3000/ticket](http://localhost:3000/ticket). The staff console is at [http://localhost:3000/staff](http://localhost:3000/staff). Local development keys are `queuebrew-local-sensor` and `queuebrew-local-staff`; production refuses those values.

## Configuration

Default development settings work without an `.env` file. For custom Compose settings, copy `.env.example` to `.env` at the repository root. Never commit populated environment files or keys.

| Variable | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | API origin used directly by the browser; defaults to `http://localhost:8080`. Embedded at build time in the production web app, so changing it requires a rebuild. |
| `FRONTEND_ORIGIN` | Allowed browser origin for API CORS; defaults to `http://localhost:3000`. Include the scheme and port where applicable. |
| `SQLITE_DATA_DIR` | Host directory mounted at `/data` by Compose; defaults to `./data`, or `./data-production` in the production example. |
| `SENSOR_API_KEY`, `STAFF_API_KEY` | Separate bearer credentials for sensor ingestion and staff actions. Compose supplies local development defaults. |
| `PUSHOVER_APP_TOKEN`, `PUSHOVER_USER_KEY` | Occupancy alert credentials. Empty values disable this sender in development. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | Web Push sender keys and contact. Use a real email address or HTTPS contact URL for production. |
| `SERIAL_PORT`, `SERIAL_BAUD` | Host bridge port selection and baud rate; automatic selection and `115200` by default. |
| `QUEUEBREW_API_URL` | API origin used by the host bridge; defaults to `http://127.0.0.1:8080`. This is separate from the browser API origin. |

The Python bridge reads process environment variables and does **not** load `.env` or `.env.production`. Export bridge settings in the shell before starting it or `bun run dev`, especially when overriding `SENSOR_API_KEY`. Compose reads its environment file independently. `SQLITE_PATH` is the backend's database-file setting; Compose already sets it to `/data/queuebrew.sqlite3`.

Keep staff and sensor credentials out of `NEXT_PUBLIC_*` variables: those variables are exposed to the browser. Enter the staff key on the staff console when prompted.

## Ticket behavior

The browser displays one active ticket at a time. While a ticket is **waiting**, its holder can cancel it and take another. After it is **called**, staff complete the service in `/staff`; the **Take another ticket** button then appears. This is a per-browser display rule, not proof of a person's identity across devices. Ticket position comes from issued tickets. The separate **Sensor occupancy** count shows `—` until the physical counter supplies readings; it is not the number of tickets ahead.

## Production run

Copy `.env.production.example` to `.env.production`. Set separate random sensor and staff keys of at least 32 characters, Pushover credentials, and VAPID keys. Set `NEXT_PUBLIC_API_URL` to the public HTTPS origin of the FastAPI service and `FRONTEND_ORIGIN` to the public HTTPS origin of the web app. Generate the VAPID pair with:

```bash
bun run vapid:generate
```

Save the printed private key only in the ignored `.env.production` file, and replace the example VAPID subject with a real email address or HTTPS contact URL. Start the production image with:

```bash
bun run start:prod
```

The production Compose project uses a separate SQLite file in `data-production/queuebrew.sqlite3` and serves the built Next.js app. Publish both the web and API origins over HTTPS for browser push notifications and PWA installation. Back up the SQLite file with SQLite's backup API or `VACUUM INTO` while the service is running; copying only the main file during WAL activity can miss recent writes.

Both Compose ports bind to `127.0.0.1`, including in production. An HTTPS reverse proxy or equivalent ingress must forward the public web origin to port 3000 and the public API origin to port 8080. These commands build and start local containers; they do not provision DNS, TLS, or a remote server. The production configuration requires all Pushover and VAPID values even if you do not intend to enable notifications yet.

Stop production with `bun run stop:prod`. Database migrations run automatically on API startup. Preserve the data directory and back it up before an upgrade; stopping containers does not delete the bind-mounted database. To restore a backup, stop the API, preserve the existing database and its WAL/SHM files, and restore a consistent SQLite backup into the configured data directory before restarting.

## Live data flow

1. Two HC-SR04 sensors detect order through a doorway. The Arduino Nano sketch sends debounced directional events over USB serial.
2. The Python bridge adds an event id and posts each event directly to FastAPI's `POST /api/observations`. FastAPI requires a sensor key and deduplicates retries.
3. Students take a ticket, choose a menu category, view their place in line, and can opt in to a turn notification. Staff call and complete tickets in the staff console.
4. Ticket timestamps provide actual waiting and service durations. The serial sensor stream supplies measured arrival and departure rates.
5. FastAPI retrains every minute on non-demo measurements. It reports held-out MAE after enough measured waits arrive; M/M/c can provide a wait estimate once arrival and service rates exist.
6. The planner tests staffing counts with M/M/c and a seeded discrete-event simulation, then groups hourly recommendations into shift blocks. Pushover sends occupancy alerts; Web Push sends ticket turn alerts.

## API reference

Open [Swagger UI](http://localhost:8080/docs) or [OpenAPI JSON](http://localhost:8080/openapi.json) on the local API for request and response schemas. The browser calls FastAPI directly; CORS must match the web origin.

| Method and route | Purpose | Access |
| --- | --- | --- |
| `GET /api/health` | API liveness | Public |
| `GET /health` | Model readiness and sample count | Public |
| `GET /api/dashboard` | Occupancy, history, and model dashboard data | Public |
| `GET /api/predict` | Wait prediction for `occupancy`, `hour`, optional `dayOfWeek` and `menuCategory` | Public |
| `GET /api/plan` | Hourly staffing and shift recommendations | Public |
| `GET /api/arena.csv` | Measured inputs and simulation comparison export | Public |
| `POST /api/observations` | Sensor observations with deduplicated event IDs | Sensor bearer key |
| `POST /api/tickets` | Create a ticket; menu category may be empty, `standard`, or `special` | Public |
| `GET /api/tickets/{ticket_id}` | Read a ticket and its waiting position | Ticket ID |
| `POST /api/tickets/{ticket_id}/cancel` | Cancel a waiting ticket | Ticket ID |
| `GET /api/tickets/queue` | List up to 50 active tickets | Staff bearer key |
| `POST /api/tickets/next` | Call the oldest waiting ticket | Staff bearer key |
| `POST /api/tickets/{ticket_id}/complete` | Complete a called ticket | Staff bearer key |
| `GET /api/push/config` | Web Push availability and public key | Public |
| `POST /api/tickets/{ticket_id}/subscription` | Subscribe a ticket to turn notifications | Ticket ID |

Protected routes use `Authorization: Bearer <key>`. Ticket IDs grant access to ticket-specific public operations; they are not user authentication. Treat ticket links and stored push subscriptions as sensitive data. CORS controls browser access, but does not authenticate callers.

For `/api/` errors, responses are plain text rather than the usual FastAPI JSON error object. Invalid request bodies return `400`, invalid keys return `401`, conflicting ticket transitions return `409`, and prediction without sufficient data returns `503`. `/api/health` reporting `ok` does not mean the model is ready or notifications were delivered.

## Model assumptions and limits

The learned wait model requires at least 10 measured wait samples. It uses linear regression below 80 samples and histogram gradient boosting from 80 samples onward. Samples are ordered by time, with the latest portion held out to calculate MAE in minutes before refitting on all samples. Retraining runs at startup and every 60 seconds. Features include sensor occupancy at arrival, local hour, weekday, and menu category; model time grouping uses `Europe/Istanbul`.

Staff planning uses arrivals from the last 30 days and available measured service durations, produces recommendations for hours 08–20, and targets a 10-minute wait. M/M/c assumes Poisson arrivals, exponential service durations, and equivalent servers. The simulation is a model-based comparison, not an Arena validation result. Sparse measurements, simultaneous crossings, or changing service patterns can affect estimates; MAE on a small holdout is not proof of cafeteria-wide accuracy.

Without a learned model, a prediction can fall back to M/M/c when an hourly staffing estimate exists. An empty database may instead show unavailable predictions, `needs-arrival-data`, or `needs-service-data`; these states are expected. Demo mode supplies presentation data only and cannot make the live model ready.

## Sensor setup

The sketch is in `hardware/arduino/queuebrew_counter/queuebrew_counter.ino`:

| Sensor | TRIG | ECHO |
| --- | --- | --- |
| A, first along the entering path | D2 | D3 |
| B, second along the entering path | D4 | D5 |

Power the HC-SR04 sensors from 5V and connect their grounds to the Nano ground. Install the serial bridge dependency and run:

```powershell
python -m pip install -r hardware/bridge/requirements.txt
$env:SERIAL_PORT = "COM3"
$env:SENSOR_API_KEY = "queuebrew-local-sensor"
bun run sensor:bridge
```

For standalone bridge development, use `bun run sensor:bridge:dev` instead of starting a second bridge alongside `bun run dev`. It automatically restarts the serial bridge after Python source edits and closes the previous serial connection. Reopening a Nano's serial port may reset the board. Arduino `.ino` changes require compiling and uploading firmware to the connected board; web/API reload does not flash hardware. Verify directional counts again after an upload or serial reconnect. The reload supervisor can be checked without hardware with `python -m unittest discover -s hardware/bridge -p "test_*.py" -v`.

For a deployed API, also set `QUEUEBREW_API_URL` to its HTTPS address and use the matching production sensor key. The bridge retries each event with the same id so an interrupted response does not count the crossing twice.

Upload the sketch with the Arduino IDE using the board and serial port matching your Nano. Firmware defaults are a 60 cm detection threshold, a 75 cm release threshold, a 1,500 ms sequence timeout, a 500 ms debounce interval, and a 70 ms sample interval, with a 25 ms gap between sensor triggers. A→B counts an arrival; B→A counts a departure. Both sensors must clear before another crossing is counted. Tune these constants in the sketch for the actual doorway and verify both directions, pauses, and closely spaced people on hardware.

The bridge retries an event up to five times and then logs a skipped event; it has no durable offline event queue. API deduplication prevents accepted retries from double-counting, but does not recover events lost during a prolonged outage. Physical calibration and recovery after missed counts remain deployment responsibilities.

## Instructor coverage

| Requirement | Implementation | Remaining validation |
| --- | --- | --- |
| Real arrival and service data | Arduino/HC-SR04 directional counter, authenticated serial bridge, service times from completed tickets | Physical calibration and measured counts in the cafeteria |
| Queue model and Arena simulation | M/M/c calculation and discrete-event simulation; `/api/arena.csv` exports measured hourly inputs and results | An actual Arena run against measured data |
| Wait prediction and staff planning | Day, hour, queue size, and menu-category features; scheduled linear / gradient-boosted model; M/M/c fallback; grouped shift blocks | Accuracy with real cafeteria data |
| Live ticketing app | Student tickets, staff call/complete/cancel actions, and five-second queue polling | Acceptance on intended devices; automated coverage is described below |
| Error monitoring and notifications | Held-out MAE, Pushover occupancy alerts, Web Push turn alerts, installable PWA shell | Real notification delivery and installation on target devices |
| Historical visualization | Live-only occupancy heat map and service-period breakdown | Representative real sensor history |

The application uses **SQLite**, matching the instructor's table. The browser and serial bridge both call the same FastAPI service; there is no second backend or application API proxy.

## Automated end-to-end checks

The browser suite starts a real FastAPI server and Next.js app, then uses a fresh temporary SQLite database for each run. It covers initial responses from every backend route, two student browsers (including a mobile viewport), ticket order and persistence, invalid staff credentials, staff call and completion, cancellation, sensor authentication and input validation, duplicate event retries, and live occupancy updates. It also checks phone-width horizontal overflow and runs automated WCAG A/AA checks on the ticket and staff pages. Failure screenshots and traces aid visual review; there is no pixel-by-pixel visual regression baseline. It uses test-only keys and disables external notification senders.

Install the backend and web dependencies and Chromium, then run from `apps/web`:

```bash
python -m pip install -r ../../services/backend/requirements.txt
bun install --frozen-lockfile
bunx playwright install chromium
bun run test:e2e
```

The suite uses ports 13000 and 18080 and refuses to reuse an existing server. CI runs the same suite on each push and pull request to `main`. These checks do not verify physical sensor calibration, notification delivery to a device, or an Arena run.

When adding or changing a backend route, add a behavior assertion to `apps/web/e2e/queue.spec.ts` and update its `coveredRoutes` inventory. The inventory is compared with FastAPI's OpenAPI schema, so a newly declared route fails CI until its coverage is reviewed. The suite also compares Next.js page files with `coveredPages`; add a browser journey when introducing a new page. Keep test data inside the suite's isolated SQLite database.

## CI scope

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) defines checks for pushes and pull requests to `main`: frontend type checking and build, Playwright journeys, backend Ruff/syntax/import checks, serial bridge unit tests, dependency audits, and API/web Docker image builds. The frontend audit is non-blocking. Docker builds use `push: false`: this workflow neither publishes images nor deploys a service. Workflow definitions and test coverage describe configured checks; consult the actual GitHub Actions run for pass/fail evidence.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Development exits with a missing bridge dependency | Install `hardware/bridge/requirements.txt` using the same Python interpreter that runs `bun run dev`. |
| Docker startup fails or a port is already allocated | Start Docker Desktop and check for other services on ports 3000/8080. Use `bun run dev:down` to stop this project's development containers. |
| Browser cannot reach the API or reports CORS errors | Check `NEXT_PUBLIC_API_URL` and `FRONTEND_ORIGIN`. `localhost` means the browser's own device; another device needs a reachable API origin and suitable ingress. |
| Staff actions or sensor events return `401` | Use the matching staff/sensor key. Export the sensor key for the host bridge as well as configuring it in Compose. |
| No card is detected, or the serial port is unavailable | Set `SERIAL_PORT`, check the USB cable/driver, and close Serial Monitor or another bridge holding the port. |
| Predictions or staffing are unavailable | Collect arrival observations and measured service/wait durations; allow the retraining interval to elapse. Demo mode does not train the model. |
| Turn notifications are unavailable or absent | Check VAPID configuration, browser permission, and the ticket subscription. Production needs HTTPS; configured credentials do not prove delivery. |
| Production refuses to start | Replace every required placeholder in `.env.production`, use different keys of at least 32 characters, and supply a real VAPID contact and HTTPS frontend origin. |

Inspect container output with `docker compose -f compose.yaml -f compose.dev.yaml logs --tail 100 api web`. For production, use `docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml logs --tail 100 api web`. Host bridge messages appear in the terminal running the development launcher or standalone bridge. Redact credentials and ticket identifiers before sharing logs.

## Validation still required

Physical sensor calibration, actual Pushover/Web Push delivery, and the Arena comparison must be verified when the hardware, credentials, and Arena are available. Production Web Push requires HTTPS. The CSV export and simulation inputs are prepared for the Arena comparison.

Arena's comparison procedure and CSV field mapping are in [docs/arena-validation.md](docs/arena-validation.md).

## Layout

```text
apps/web/       Dashboard, ticket PWA, and staff console
services/backend/  FastAPI REST API, SQLite schema, ticketing, notifications, and wait model
hardware/       Arduino firmware and serial bridge
docs/           Arena validation procedure
compose.yaml    Local development
compose.production.yaml  Production image and secret requirements
```
