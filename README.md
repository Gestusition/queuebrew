# QueueBrew

![CI](../../actions/workflows/ci.yml/badge.svg)

QueueBrew collects cafeteria arrivals and service measurements, displays the live queue, issues student tickets, predicts waiting time, and recommends staffing for busy hours.

It runs as three web apps that share one FastAPI service:

| App | Port | Who | What |
| --- | --- | --- | --- |
| Ticket | 3000 | Students | Take a ticket, follow its position, opt in to a turn notification |
| Staff | 3001 | Staff | Call the next ticket and complete service |
| Admin | 3002 | Admins | Everything: dashboard, patterns, model health, staffing plan, ticket and staff views, cafeteria profile, roles, demo and simulation controls |

Every app requires a Google sign-in. Hardware is needed for measured occupancy, but ticketing, browser demo mode, and simulation mode work without a connected counter.

## Contents

- [Run locally](#run-locally)
- [Open the apps from a phone](#open-the-apps-from-a-phone)
- [Sign-in and roles](#sign-in-and-roles)
- [Rate limits](#rate-limits)
- [Cafeteria profile](#cafeteria-profile)
- [Simulation mode](#simulation-mode)
- [Configuration](#configuration)
- [Ticket behavior](#ticket-behavior)
- [Production run](#production-run)
- [Live data flow](#live-data-flow)
- [API reference](#api-reference)
- [Model assumptions and limits](#model-assumptions-and-limits)
- [Sensor setup](#sensor-setup)
- [Automated checks](#automated-checks)
- [Troubleshooting](#troubleshooting)
- [Validation still required](#validation-still-required)

## Tech stack

- **Web apps:** Next.js 16, React 19, TypeScript, and Tailwind CSS 4 in a Bun workspace (`apps/ticket`, `apps/staff`, `apps/admin`, `packages/shared`)
- **API:** Python, FastAPI, and Uvicorn
- **Data and prediction:** SQLite, scikit-learn, and M/M/c queue modeling
- **Sensor hardware:** Arduino Nano firmware with HC-SR04 sensors; Python serial bridge using pySerial
- **Simulation:** discrete-event virtual circuit in the bridge
- **Notifications:** Web Push (`pywebpush`) and Pushover
- **Development and deployment:** Bun 1.4.2 and Docker Compose

## Run locally

Install Bun 1.4.2, Python 3.12 or later, and Docker Desktop with Docker Compose 2.23 or later. Install the host USB bridge dependency once with `python -m pip install -r hardware/bridge/requirements.txt`. Start Docker Desktop, then run from the repository root:

```bash
bun run dev
```

No root `bun install` is required for the launcher; Docker installs web and API dependencies. Keep the command running. Compose Watch syncs app and shared-package edits into the containers, restarts the API after backend edits, and rebuilds after dependency changes. The same command runs the USB sensor bridge on the host and reloads it after Python edits. With no card attached it prints `No card detected. Waiting to plug in...` once. Stop everything with Ctrl+C; SQLite data in `data/` is preserved. `bun run dev:down` stops leftover development containers.

Open [Ticket](http://localhost:3000), [Staff](http://localhost:3001), or [Admin](http://localhost:3002) and continue with Google. Sign-in needs the Google OAuth clients described in [Sign-in and roles](#sign-in-and-roles). A new database starts empty. To present sample data, open **Admin → Settings → Enable demo mode**; demo data is generated in the browser from the cafeteria profile and never written to SQLite or used for training.

## Open the apps from a phone

```bash
bun run dev:lan
```

LAN mode publishes ports 3000 to 3002 on every network interface and prints addresses such as `http://192.168.1.25:3000`. Each app proxies `/api/*` to FastAPI, so the phone needs only the app port; the API stays bound to `127.0.0.1`. No certificate has to be installed on the phone. Use LAN mode only on trusted networks: anyone on the network can reach the apps.

Plain HTTP on a LAN address has two browser limits: Google does not accept LAN IP addresses as OAuth redirect targets, and Web Push needs HTTPS. QueueBrew therefore signs phones in with Google's device flow (enter a code at google.com/device), and turn notifications stay off on LAN HTTP. Both work normally on `localhost` and on HTTPS deployments.

## Sign-in and roles

| Role | Access |
| --- | --- |
| Student | Ticket app: one active ticket, only their own tickets |
| Staff | Student access plus the staff console (record register payments) and plan/prediction data |
| Admin | Everything, including the cafeteria profile, roles, and simulation controls |

Emails in `ADMIN_EMAILS` are created as admins the first time the API starts; after that, roles are managed in Admin settings, including those accounts. Admins also have every staff permission. Other accounts start as students; admins promote them in **Admin → Settings → People and roles**, also before their first sign-in. `ALLOWED_EMAIL_DOMAINS` can restrict sign-in to school domains. Sessions are HttpOnly cookies valid for `SESSION_DAYS` (7 by default). Cookies are scoped to the host, so one sign-in covers all three ports.

Google sign-in uses two OAuth clients from one Google Cloud project (APIs & Services → Credentials):

1. **Web application** client (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`). Add every origin in `PUBLIC_ORIGINS` as an authorized redirect URI with the suffix `/api/auth/google/callback`. The development defaults are `http://localhost:3000` to `:3002` and the same ports on `127.0.0.1`.
2. **TVs and Limited Input devices** client (`GOOGLE_DEVICE_CLIENT_ID`, `GOOGLE_DEVICE_CLIENT_SECRET`) for phones on the LAN.

The OAuth consent screen needs the `openid`, `email`, and `profile` scopes; while the app is in testing, add each Google account as a test user. The sign-in page offers Google only. `AUTH_DEV_LOGIN` enables an email sign-in endpoint for the automated tests; it is off by default and refused in production. Admins cannot remove their own admin role, and the last admin cannot be demoted.

The bridge is a device, not a person: it sends the `SENSOR_TOKEN` shared secret in `X-Sensor-Token`. An empty token disables the check in development; production requires one of at least 24 characters.

## Rate limits

The API limits requests per minute in memory, separately for each scope. A request over the limit gets `429 Too many requests` with a `Retry-After` header; the window is the last 60 seconds.

| Scope | Routes | Key | Default |
| --- | --- | --- | --- |
| Sign-in | Google redirect start and callback, device sign-in start, test sign-in | Client address, plus a shared cap for all clients | 30, shared 600 |
| Device poll | `POST /api/auth/device/poll` | Client address | 120 |
| Ticket actions | Take, cancel, and push subscription | Signed-in user | 20 |
| Staff actions | Call next, complete, record and undo payments | Signed-in user | 120 |
| Admin changes | Profile, roles, simulation controls | Signed-in user | 60 |
| Heavy reads | Dashboard, plan, prediction, Arena export | Signed-in user | 300 |

The sensor bridge and the virtual circuit (`POST /api/observations`, `GET /api/simulation/clock`, `POST /api/simulation/payments`) are not limited, so a fast simulation clock keeps working; they already require the sensor token. Session checks, configuration, health, and the simulation status read by the admin pages each second are not limited either.

Browsers reach the API through the Next.js `/api` proxy, so the sign-in scopes use the last `X-Forwarded-For` address when the direct peer is a loopback or private address. A client can set that header itself, which is why the sign-in scope also has a shared cap. Many students on one campus network may share an address; raise `RATE_LIMIT_AUTH_PER_MINUTE` if sign-ins at the lunch peak are refused. Counters reset when the API restarts and are not shared between API processes.

## Cafeteria profile

Operating values live in one profile instead of the code. It is seeded from [`services/backend/cafeteria.default.json`](services/backend/cafeteria.default.json), stored in the SQLite `settings` table, and edited in **Admin → Settings → Cafeteria profile**:

- time zone, opening and closing hours, and named service periods for the dashboard breakdown
- arrival intervals with relative weights, expected customers per weekday, and wet dish share
- service stations in order with server counts and mean service seconds (separate mean for wet dishes)
- menu categories offered on tickets
- high demand alert threshold, target wait, maximum utilization, and the largest staff count to suggest
- simulated sensor miss and double count rates

The defaults follow the Industrial Engineering hand-off: service 11:30 to 15:00, interval weights 100/200/100/60/30/10, 500 customers Monday to Wednesday, 450 Thursday, 400 Friday, a 0.4 wet dish share, and soup and rice, main dish, and payment stations with one server each. The station service times are placeholders estimated from that hand-off's queue lengths; replace them with measured means.

Saving the profile retrains the model and recalculates staffing. Operational limits that are not cafeteria-specific are environment variables (see [Configuration](#configuration)). Firmware pins, thresholds, and timing are in [`hardware/arduino/queuebrew_counter/config.h`](hardware/arduino/queuebrew_counter/config.h).

## Simulation mode

Turn on **Admin → Settings → Enable simulation mode** (under the demo switch). `bun run dev` already runs the virtual circuit next to the USB bridge; it idles until simulation mode is on.

Simulation mode runs the whole stack as if a counter were attached. The virtual circuit stands in for the USB card: customers arrive by a time-varying Poisson process shaped by the profile, pass the stations in order with gamma-distributed service times, and leave. The entrance and exit sensors report crossings with the profile's miss and double count rates. Crossings go through the bridge's normal delivery path with event ids and retries, stamped with simulated time.

The API owns the simulated clock. **Admin → Dashboard** and **Settings → Simulation** show the simulated time and a speed slider from 0.25x through real time (1x) to 300x, plus pause, restart day, and next service day. After closing time the clock jumps to the next day with expected customers; anyone still inside leaves at the jump.

The switch applies to every app and user. Both modes share the SQLite file: simulated crossings are stored with source `simulation` and tickets with mode `simulation`, and every dashboard, forecast, and staffing query reads only the active mode, so simulated records never mix with live sensor history. A real counter that stays connected keeps recording live data with wall time. Demo mode is separate: it stays in the browser and works in either mode. Simulated crossings feed occupancy, history, and arrival rates; like real sensors they carry no service times, so learned predictions and staffing still need completed tickets.

`bun run sensor:simulate` runs only the virtual circuit against an API that is already in simulation mode.

## Configuration

Default development settings work without an `.env` file. For custom settings, copy `.env.example` to `.env` at the repository root. `bun run dev` also loads `.env` for the host bridge; process variables take precedence. Never commit populated environment files or keys.

| Variable | Purpose |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google web OAuth client for localhost and HTTPS origins. |
| `GOOGLE_DEVICE_CLIENT_ID`, `GOOGLE_DEVICE_CLIENT_SECRET` | Google device-flow client for phones on the LAN. |
| `ADMIN_EMAILS` | Comma-separated emails created as admins on first start; manage roles in Admin settings afterwards. Required in production. |
| `ALLOWED_EMAIL_DOMAINS` | Optional comma-separated domains allowed to sign in. |
| `PUBLIC_ORIGINS` | Origins allowed to start the Google redirect flow; defaults to localhost and 127.0.0.1 ports 3000 to 3002. |
| `AUTH_DEV_LOGIN` | Email sign-in endpoint for automated tests; off by default, refused in production. |
| `SENSOR_TOKEN` | Shared secret between bridge and API. |
| `SQLITE_DATA_DIR` | Host directory mounted at `/data`. |
| `QUEUEBREW_MODE` | Initial data mode (`live` or `simulation`) before an admin changes it. |
| `FRONTEND_ORIGIN` | Allowed CORS origin for direct API calls; browsers normally use the same-origin `/api` proxy. |
| `PUSHOVER_APP_TOKEN`, `PUSHOVER_USER_KEY` | Occupancy alert credentials. Empty values disable this sender in development. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | Web Push sender keys and contact. |
| `SERIAL_PORT`, `SERIAL_BAUD`, `SERIAL_VENDOR_IDS` | Host bridge port selection, baud rate, and extra USB vendor ids. |
| `QUEUEBREW_API_URL` | API origin used by the host bridge; defaults to `http://127.0.0.1:8080`. |
| `NEXT_PUBLIC_POLL_INTERVAL_MS` | Browser refresh interval; 5000 by default. |
| `RATE_LIMIT_ENABLED` | Request limits described in [Rate limits](#rate-limits); on by default. |
| `RATE_LIMIT_AUTH_PER_MINUTE`, `RATE_LIMIT_AUTH_TOTAL_PER_MINUTE`, `RATE_LIMIT_DEVICE_POLL_PER_MINUTE`, `RATE_LIMIT_TICKET_WRITES_PER_MINUTE`, `RATE_LIMIT_STAFF_WRITES_PER_MINUTE`, `RATE_LIMIT_ADMIN_WRITES_PER_MINUTE`, `RATE_LIMIT_READS_PER_MINUTE` | Requests per minute for each scope; defaults 30, 600, 120, 20, 120, 60, and 300. |
| `RETRAIN_INTERVAL_SECONDS`, `MIN_TRAINING_SAMPLES`, `BOOSTING_MIN_SAMPLES`, `MIN_SERVICE_SAMPLES`, `HISTORY_DAYS`, `MAX_OCCUPANCY`, `ALERT_COOLDOWN_MINUTES`, `SESSION_DAYS`, `MAX_PARTY_SIZE` | Operational limits; defaults 60, 10, 80, 10, 30, 1000, 30, 7, and 10. |

## Ticket behavior

A signed-in student holds at most one active ticket; taking another while one is waiting or called returns the existing ticket. While a ticket is **waiting**, its holder can cancel it. After it is **called**, staff complete the service; **Take another ticket** then appears. Students can read and cancel only their own tickets. Ticket position comes from issued tickets. The separate **Sensor occupancy** card shows the counter's reading, which restarts each local day so overnight drift does not carry over.

## Production run

Copy `.env.production.example` to `.env.production`. Set Google clients, `ADMIN_EMAILS`, `PUBLIC_ORIGINS`, a random `SENSOR_TOKEN`, Pushover credentials, and VAPID keys. Generate the VAPID pair with `bun run vapid:generate`. Start and stop with:

```bash
bun run start:prod
bun run stop:prod
```

The production project builds the three apps and stores data in `data-production/`. All ports bind to `127.0.0.1`; an HTTPS reverse proxy must publish the three app origins (for example `ticket.`, `staff.`, and `admin.` hosts) and forward each to its port. The API needs no public origin because every app proxies `/api/*` to it; the bridge reaches it locally or through your own secure tunnel. These commands do not provision DNS, TLS, or a server. Back up SQLite with its backup API or `VACUUM INTO` while running.

## Live data flow

1. Two HC-SR04 sensors detect order through a doorway. The Arduino Nano sketch sends debounced directional events over USB serial.
2. The bridge adds an event id and posts each event with the sensor token to `POST /api/observations`. FastAPI validates and deduplicates. In simulation mode the virtual circuit replaces the serial port.
3. Signed-in students take tickets and choose a menu category; staff call and complete them.
4. Ticket timestamps provide actual waiting and service durations; the sensor stream supplies arrival and departure rates.
5. FastAPI retrains on a fixed interval on non-demo measurements and reports held-out MAE.
6. The planner tests staffing counts with M/M/c and a seeded discrete-event simulation, then groups recommendations into shift blocks. Pushover sends occupancy alerts; Web Push sends ticket turn alerts.

## API reference

Open [Swagger UI](http://localhost:8080/docs) on the local API for schemas. Browsers call the API through their app's `/api` proxy.

| Method and route | Purpose | Access |
| --- | --- | --- |
| `GET /api/health`, `GET /health` | API liveness; model readiness | Public |
| `GET /api/config` | Cafeteria profile and data mode | Public |
| `GET /api/auth/session` | Current user and available sign-in methods | Public |
| `GET /api/auth/google/login`, `GET /api/auth/google/callback` | Google redirect sign-in | Public |
| `POST /api/auth/device/start`, `POST /api/auth/device/poll` | Google device sign-in | Public |
| `POST /api/auth/dev-login` | Email sign-in for automated tests | Only with `AUTH_DEV_LOGIN` |
| `POST /api/auth/logout` | End the session | Public |
| `GET /api/dashboard` | Occupancy, history, and prediction | Signed in |
| `POST /api/tickets` | Take a ticket or return the active one | Signed in |
| `GET /api/tickets/{id}`, `POST /api/tickets/{id}/cancel` | Read or cancel a ticket | Owner or staff |
| `POST /api/tickets/{id}/subscription` | Subscribe a ticket to turn notifications | Owner |
| `GET /api/push/config` | Web Push availability and public key | Public |
| `GET /api/tickets/queue`, `POST /api/tickets/next`, `POST /api/tickets/{id}/complete` | Staff queue actions | Staff |
| `POST /api/payments`, `POST /api/payments/undo`, `GET /api/payments/today` | Record a register payment (with party size), undo your latest within two minutes, today's register summary | Staff |
| `GET /api/predict`, `GET /api/plan`, `GET /api/arena.csv` (and unprefixed aliases) | Prediction, staffing plan, Arena export | Staff |
| `GET /api/simulation` | Simulated clock and circuit status | Staff |
| `POST /api/simulation` | Speed, pause, restart day, next service day | Admin |
| `GET /api/simulation/clock` | Clock for the virtual circuit | Sensor token |
| `POST /api/observations` | Sensor crossings; `recordedAt` only in simulation mode | Sensor token |
| `POST /api/simulation/payments` | Register payments from the virtual circuit | Sensor token, simulation mode |
| `POST /api/admin/config` | Save the cafeteria profile | Admin |
| `GET /api/admin/users`, `POST /api/admin/users` | List people and set roles | Admin |

`/api/` errors are plain text: `400` invalid input, `401` sign-in or sensor token required, `403` role too low, `409` conflicting transition or mode, `503` missing data or configuration.

## Model assumptions and limits

Waits are measured at the only register: staff press **Payment done** in the staff console each time a customer, or a group paying together (party size), pays. Payments are matched first in, first out to the entrance counts of the same local day, so each paying person gives one wait from their arrival to the payment; waits over 180 minutes are dropped, and matching stops for the day when the entrance counts run out. When the payer arrived before the previous payment, the gap between the two payments divided by the party size is one service time. In simulation mode the virtual circuit records a payment whenever a customer leaves the last station. Missed or double entrance counts shift the matching, so measured waits are only as accurate as the sensor calibration and the staff presses.

The learned wait model needs `MIN_TRAINING_SAMPLES` measured waits (10 by default). It uses linear regression below `BOOSTING_MIN_SAMPLES` (80) and histogram gradient boosting from there. The latest samples are held out for MAE before refitting on all samples. Features are occupancy at arrival, local hour, weekday, and one indicator per profile menu category, in the profile's time zone.

Staff planning uses arrivals from the last `HISTORY_DAYS` days and measured service durations (from payment intervals) (or, until `MIN_SERVICE_SAMPLES` exist, the slowest station mean from the cafeteria profile) for the profile's open hours, and searches up to the profile's staff maximum for the target wait and utilization. M/M/c assumes Poisson arrivals, exponential service, and equivalent servers. The simulation is a model-based comparison, not an Arena validation result. Until the learned model is ready, the estimated wait is the larger of the M/M/c wait and the time to serve the people already in line at the slowest station. Demo mode cannot make the live model ready.

## Sensor setup

Pins, thresholds, and timing are in `hardware/arduino/queuebrew_counter/config.h`:

| Sensor | TRIG | ECHO |
| --- | --- | --- |
| A, first along the entering path | D2 | D3 |
| B, second along the entering path | D4 | D5 |

Power the HC-SR04 sensors from 5V and connect their grounds to the Nano ground. The sensors face each other across the doorway as light barriers, at about waist height, with A on the outer side and B offset 20 to 25 cm further inside; below about 10 cm of offset, arm swing makes the direction unreliable.

After each reset (including every USB reconnect) the sketch measures the empty doorway for about 1.2 seconds and uses the upper quartile as each sensor's baseline, so keep the doorway clear then. A beam counts as blocked when a reading differs from its baseline by more than 30 cm (including no echo) and as clear again within 15 cm. Defaults: one ping every 15 ms alternating A and B (each sensor every 30 ms), a 25 ms echo timeout (about 4.3 m), and three agreeing readings before a beam changes state. A beam that stays blocked by something stationary for 10 seconds adopts that reading as its new baseline; a steady reading longer than the baseline (someone stood in the doorway during calibration) is adopted after 2 seconds. A passage lasts until both beams are clear. It counts as an arrival when A was blocked and cleared before B, and as a departure for the reverse; a passage that blocks only one beam or backs out is ignored. People who never leave both beams clear between them count as one. Set `DEBUG_EVENTS` to print baselines and beam changes in the Serial Monitor during calibration. Tune the values for the actual doorway and verify both directions, pauses, and closely spaced people on hardware.

```powershell
python -m pip install -r hardware/bridge/requirements.txt
$env:SERIAL_PORT = "COM3"
bun run sensor:bridge
```

Use `bun run sensor:bridge:dev` for a standalone bridge with source reload, never alongside `bun run dev`. Reopening a Nano's serial port may reset the board; recheck directional counts after uploads or reconnects. The bridge retries an event up to five times with the same id and has no durable offline queue.

During the initial breadboard test with hand-triggered sensor sequences on 2026-10-21, the user reported that `+1` entry and `-1` exit counting worked. Calibration at the installed doorway and accuracy with real people still require validation.

## Automated checks

The Playwright suite in `tests/e2e` starts FastAPI with a fresh temporary SQLite database and the three Next.js apps on ports 18080 and 13000 to 13002, with notification senders disabled and development sign-in on. It covers every API route's access rules and initial state, sign-in gates and role refusals, demo isolation, two students (one on a mobile viewport) with staff call, completion, and cancellation, one-ticket-per-student and ticket privacy, sensor token checks and deduplication, live occupancy, profile editing and role management, and WCAG A/AA checks with phone-width overflow checks on the sign-in, ticket, staff, and admin settings pages.

```bash
python -m pip install -r services/backend/requirements.txt
bun install --frozen-lockfile
cd tests/e2e && bunx playwright install chromium && bun run test
```

When changing backend routes, update `coveredRoutes` in `tests/e2e/queue.spec.ts`; for new pages, update `coveredPages`. Bridge and virtual circuit unit tests run with `python -m unittest discover -s hardware/bridge -p "test_*.py" -v`. These checks do not verify Google sign-in against real Google accounts, physical sensor calibration, notification delivery, or an Arena run.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs type checks and builds for the three apps, the Playwright suite, backend Ruff/syntax/import checks, bridge tests, dependency audits, and Docker image builds without publishing them.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Development exits with a missing bridge dependency | Install `hardware/bridge/requirements.txt` with the Python that runs `bun run dev`. Simulation mode does not need it. |
| A port is already allocated | Check for other services on 3000 to 3002 and 8080; run `bun run dev:down`. |
| The phone cannot open the app | Use `bun run dev:lan`, the printed address, and the same network; allow the ports through the Windows firewall. |
| Google sign-in says the address cannot use the redirect flow | Open the app on localhost, add the origin to `PUBLIC_ORIGINS` and the OAuth client, or configure the device client. |
| The bridge reports a rejected sensor token | Use the same `SENSOR_TOKEN` for the API and the bridge. |
| Simulation shows "Virtual circuit not connected" | Keep `bun run dev` running, or run `bun run sensor:simulate` if the API runs elsewhere. |
| Predictions or staffing are unavailable | Collect arrivals and measured service or wait durations; demo mode does not train the model. |
| Turn notifications are unavailable | Web Push needs HTTPS (or localhost) and VAPID keys. |

Inspect containers with `docker compose -f compose.yaml -f compose.dev.yaml logs --tail 100 api ticket staff admin`.

## Validation still required

Google sign-in with real accounts, physical sensor calibration, Pushover and Web Push delivery, and the Arena comparison must be verified with the actual credentials, hardware, and Arena model. Measured station service times should replace the profile placeholders. Arena's procedure is in [docs/arena-validation.md](docs/arena-validation.md).

## Layout

```text
apps/ticket/       Student ticket app (port 3000)
apps/staff/        Staff console (port 3001)
apps/admin/        Admin dashboard, settings, and simulation controls (port 3002)
apps/Dockerfile    Shared image for the three apps
packages/shared/   Ticket view, staff console, sign-in, header, API helpers, profile types
services/backend/  FastAPI API, SQLite migrations, auth, simulation clock, model
hardware/          Arduino firmware, serial bridge, and virtual circuit
tests/e2e/         Playwright suite
docs/              Arena validation procedure
```
