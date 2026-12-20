# QueueBrew

![CI](../../actions/workflows/ci.yml/badge.svg)

QueueBrew counts people entering the cafeteria and estimates how long someone entering now will queue, from the door entries, the day's shift plan, and the pace of the line shown by register payments. It alerts staff in the apps when the wait gets long and checks the estimate against waits measured at the register.

It runs as two web apps that share one FastAPI service:

| App | Port | Who | What |
| --- | --- | --- | --- |
| Staff | 3000 | Staff | Press **Payment done** at the register for each customer or group (with party size), undo a mistaken press, see the estimated wait, today's count, and the long wait alert |
| Admin | 3001 | Admins | Everything: dashboard, entry patterns, model health, the daily shift plan, the staff console, cafeteria profile, roles, demo and simulation controls |

Every app requires a Google sign-in. Hardware is needed for live door entries, but payment recording, browser demo mode, and simulation mode work without a connected counter.

## Contents

- [Run locally](#run-locally)
- [Open the apps from a phone](#open-the-apps-from-a-phone)
- [Sign-in and roles](#sign-in-and-roles)
- [Rate limits](#rate-limits)
- [Cafeteria profile](#cafeteria-profile)
- [Simulation mode](#simulation-mode)
- [Configuration](#configuration)
- [Register payments](#register-payments)
- [What the apps tell people to do](#what-the-apps-tell-people-to-do)
- [Shift plan](#shift-plan)
- [Production run](#production-run)
- [Live data flow](#live-data-flow)
- [API reference](#api-reference)
- [Wait model](#wait-model)
- [Sensor setup](#sensor-setup)
- [Automated checks](#automated-checks)
- [Troubleshooting](#troubleshooting)
- [Validation still required](#validation-still-required)

## Tech stack

- **Web apps:** Next.js 16, React 19, TypeScript, and Tailwind CSS 4 in a Bun workspace (`apps/staff`, `apps/admin`, `packages/shared`)
- **API:** Python, FastAPI, and Uvicorn
- **Data and prediction:** SQLite, NumPy, and scikit-learn (fluid queue estimate corrected by gradient boosting)
- **Sensor hardware:** Arduino Nano firmware with HC-SR04 sensors; Python serial bridge using pySerial
- **Simulation:** discrete-event virtual circuit in the bridge
- **Alerts:** in-app long wait alerts and optional browser push for signed-in staff and admins
- **Development and deployment:** Bun 1.4.2 and Docker Compose

## Run locally

Install Bun 1.4.2, Python 3.12 or later, and Docker Desktop with Docker Compose 2.23 or later. Install the host USB bridge dependency once with `python -m pip install -r hardware/bridge/requirements.txt`. Start Docker Desktop, then run from the repository root:

```bash
bun run dev
```

No root `bun install` is required for the launcher; Docker installs web and API dependencies. Keep the command running. Compose Watch syncs app and shared-package edits into the containers, restarts the API after backend edits, and rebuilds after dependency changes. The same command runs the USB sensor bridge on the host and reloads it after Python edits. With no card attached it prints `No card detected. Waiting to plug in...` once. Stop everything with Ctrl+C; SQLite data in `data/` is preserved. `bun run dev:down` stops leftover development containers.

Open [Staff](http://localhost:3000) or [Admin](http://localhost:3001) and continue with Google. Sign-in needs the Google OAuth clients described in [Sign-in and roles](#sign-in-and-roles). A new database starts empty. To present sample data, open **Admin → Settings → Enable demo mode**; demo data is generated in the browser from the cafeteria profile and never written to SQLite.

## Open the apps from a phone

```bash
bun run dev:lan
```

LAN mode publishes ports 3000 and 3001 on every network interface and prints addresses such as `http://192.168.1.25:3000`. Each app proxies `/api/*` to FastAPI, so the phone needs only the app port; the API stays bound to `127.0.0.1`. No certificate has to be installed on the phone. Use LAN mode only on trusted networks: anyone on the network can reach the apps.

Google does not accept LAN IP addresses as OAuth redirect targets, so QueueBrew signs phones on plain HTTP LAN addresses in with Google's device flow (enter a code at google.com/device). The redirect flow works normally on `localhost` and on HTTPS deployments.

## Sign-in and roles

| Role | Access |
| --- | --- |
| Student | No app access. New accounts start here until an admin assigns a role. |
| Staff | The staff console: record register payments and see the estimated wait |
| Admin | Everything, including the shift plan, model health, cafeteria profile, roles, and simulation controls |

Emails in `ADMIN_EMAILS` are created as admins the first time the API starts; after that, roles are managed in Admin settings, including those accounts. Admins also have every staff permission. Other accounts start as students, which opens no app; admins promote them in **Admin → Settings → People and roles**, also before their first sign-in. `ALLOWED_EMAIL_DOMAINS` can restrict sign-in to school domains. Sessions are HttpOnly cookies valid for `SESSION_DAYS` (7 by default). Cookies are scoped to the host, so one sign-in covers both ports.

Google sign-in uses two OAuth clients from one Google Cloud project (APIs & Services → Credentials):

1. **Web application** client (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`). Add every origin in `PUBLIC_ORIGINS` as an authorized redirect URI with the suffix `/api/auth/google/callback`. The development defaults are `http://localhost:3000` (staff) and `http://localhost:3001` (admin) and the same ports on `127.0.0.1`, so register `http://localhost:3000/api/auth/google/callback`, `http://localhost:3001/api/auth/google/callback`, `http://127.0.0.1:3000/api/auth/google/callback`, and `http://127.0.0.1:3001/api/auth/google/callback`.
2. **TVs and Limited Input devices** client (`GOOGLE_DEVICE_CLIENT_ID`, `GOOGLE_DEVICE_CLIENT_SECRET`) for phones on the LAN.

The OAuth consent screen needs the `openid`, `email`, and `profile` scopes; while the app is in testing, add each Google account as a test user. The sign-in page offers Google only. `AUTH_DEV_LOGIN` enables an email sign-in endpoint for the automated tests; it is off by default and refused in production. Admins cannot remove their own admin role, and the last admin cannot be demoted.

The bridge is a device, not a person: it sends the `SENSOR_TOKEN` shared secret in `X-Sensor-Token`. An empty token disables the check in development; production requires one of at least 24 characters.

## Rate limits

The API limits requests per minute in memory, separately for each scope. A request over the limit gets `429 Too many requests` with a `Retry-After` header; the window is the last 60 seconds.

| Scope | Routes | Key | Default |
| --- | --- | --- | --- |
| Sign-in | Google redirect start and callback, device sign-in start, test sign-in | Client address, plus a shared cap for all clients | 30, shared 600 |
| Device poll | `POST /api/auth/device/poll` | Client address | 120 |
| Staff actions | Record and undo payments | Signed-in user | 120 |
| Admin changes | Profile, shift plan, roles, simulation controls | Signed-in user | 60 |
| Heavy reads | Dashboard, model health | Signed-in user | 300 |

The sensor bridge and the virtual circuit (`POST /api/observations`, `GET /api/simulation/clock`, `POST /api/simulation/observations`, `POST /api/simulation/payments`) are not limited, so a fast simulation clock keeps working; they already require the sensor token. Session checks, configuration, health, and the simulation status read by the admin pages each second are not limited either.

Browsers reach the API through the Next.js `/api` proxy, so the sign-in scopes use the last `X-Forwarded-For` address when the direct peer is a loopback or private address. A client can set that header itself, which is why the sign-in scope also has a shared cap. Many people on one campus network may share an address; raise `RATE_LIMIT_AUTH_PER_MINUTE` if sign-ins at the lunch peak are refused. Counters reset when the API restarts and are not shared between API processes.

## Cafeteria profile

Operating values live in one profile instead of the code. It is seeded from [`services/backend/cafeteria.default.json`](services/backend/cafeteria.default.json), stored in the SQLite `settings` table, and edited in **Admin → Settings → Cafeteria profile**:

- time zone, opening and closing times (11:30 and 15:00), and named service periods for the dashboard breakdown
- arrival intervals with relative weights and expected customers per weekday, each with an automatic switch (on by default): once the door counter has recorded service days, the profile in effect uses the median entries of each measured weekday and the measured share of entries in each interval, and Settings shows those values and how many days they come from. Without measured days the entered values apply. These values drive the simulation and demo; staffing plans read measured entries directly
- the two stations, the serving counter and payment, with their names and usual staff, and the items every customer gets at each (soup, side dish, and main dish at the counter, payment at the register) with the mean and standard deviation of their service seconds; the same person serves the soup and the side dish, so the model adds those two times
- the long wait alert in minutes, shown on the staff console and the admin dashboard and used as the target of the automatic shift plan
- automatic staffing (on by default)
- simulated sensor miss and double count rates

The defaults follow the Industrial Engineering hand-off: service 11:30 to 15:00, interval weights 100/200/100/60/30/10, 500 customers Monday to Wednesday, 450 Thursday, and 400 Friday. Service times were measured on 27 Nov 2026 with 50 customers per station: soup 6.10 s (standard deviation 1.42), side dish (rice or pasta) 8.72 s (2.28), main dish 19.26 s (4.00, wet and dry dishes pooled), and payment 13.62 s (6.85). The cafeteria has one serving counter, where every customer gets one soup, one side dish, and one main dish from usually two people, and one register; the usual staff default to 2 and 1. The daily [shift plan](#shift-plan) changes that for given times. From 14:00 to 15:00 the staff take their meal break and one person serves the few customers who come; the model does not simulate breaks, and with about 10 customers in that hour the effect on waits is small.

Saved values apply to the next estimate at once. Operational limits that are not cafeteria-specific are environment variables (see [Configuration](#configuration)). Firmware pins, thresholds, and timing are in [`hardware/arduino/queuebrew_counter/config.h`](hardware/arduino/queuebrew_counter/config.h).

## Simulation mode

Turn on **Admin → Settings → Enable simulation mode** (under the demo switch). `bun run dev` already runs the virtual circuit next to the USB bridge; it idles until simulation mode is on.

Simulation mode runs the whole stack as if a counter were attached. The virtual circuit stands in for the USB card: customers enter by a time-varying Poisson process shaped by the profile, walk the profile's door to line time, and pass the serving counter (soup and side dish, then the main dish) and the register, with gamma-distributed service times that match each step's mean and standard deviation. The counter and the register have their usual staff from the profile, changed by the simulated day's shift plan, and a staff member who goes off shift finishes the current customer. The counter's staff are split between the two steps as the wait model splits them, and one person alone serves each customer both steps in turn. The door sensor reports each entry with the profile's miss and double count rates; exits are not simulated because the wait model does not use them. Entries go in one batch per poll, each with its own simulated time, through the bridge's normal delivery path with event ids and retries.

The API owns the simulated clock. **Admin → Dashboard** and **Settings → Simulation** show the simulated time and a speed slider from 0.25x through real time (1x) to 300x, plus pause, restart day, and next service day. After closing time the clock jumps to the next day with expected customers; anyone still in line leaves without paying at the jump.

The switch applies to every app and user. Both modes share the SQLite file: simulated entries are stored with source `simulation`, payments and shift plans with mode `simulation`, and every dashboard, estimate, and model check reads only the active mode, so simulated records never mix with live history. A real counter that stays connected keeps recording live data with wall time. Demo mode is separate: it stays in the browser and works in either mode. The virtual circuit also records a payment whenever a customer leaves the register, so in simulation mode the pace calibration works from the second simulated day with payments, and the model check compares the estimates with the circuit's own waits.

`bun run sensor:simulate` runs only the virtual circuit against an API that is already in simulation mode.

## Configuration

Default development settings work without an `.env` file. For custom settings, copy `.env.example` to `.env` at the repository root. `bun run dev` also loads `.env` for the host bridge; process variables take precedence. Never commit populated environment files or keys.

| Variable | Purpose |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google web OAuth client for localhost and HTTPS origins. |
| `GOOGLE_DEVICE_CLIENT_ID`, `GOOGLE_DEVICE_CLIENT_SECRET` | Google device-flow client for phones on the LAN. |
| `ADMIN_EMAILS` | Comma-separated emails created as admins on first start; manage roles in Admin settings afterwards. Required in production. |
| `ALLOWED_EMAIL_DOMAINS` | Optional comma-separated domains allowed to sign in. |
| `PUBLIC_ORIGINS` | Origins allowed to start the Google redirect flow; defaults to localhost and 127.0.0.1 ports 3000 and 3001. |
| `AUTH_DEV_LOGIN` | Email sign-in endpoint for automated tests; off by default, refused in production. |
| `SENSOR_TOKEN` | Shared secret between bridge and API. |
| `SQLITE_DATA_DIR` | Host directory mounted at `/data`. |
| `QUEUEBREW_MODE` | Initial data mode (`live` or `simulation`) before an admin changes it. |
| `FRONTEND_ORIGIN` | Allowed CORS origin for direct API calls; browsers normally use the same-origin `/api` proxy. |
| `SERIAL_PORT`, `SERIAL_BAUD`, `SERIAL_VENDOR_IDS` | Host bridge port selection, baud rate, and extra USB vendor ids. |
| `QUEUEBREW_API_URL` | API origin used by the host bridge; defaults to `http://127.0.0.1:8080`. |
| `NEXT_PUBLIC_POLL_INTERVAL_MS` | Browser refresh interval; 5000 by default. |
| `RATE_LIMIT_ENABLED` | Request limits described in [Rate limits](#rate-limits); on by default. |
| `RATE_LIMIT_AUTH_PER_MINUTE`, `RATE_LIMIT_AUTH_TOTAL_PER_MINUTE`, `RATE_LIMIT_DEVICE_POLL_PER_MINUTE`, `RATE_LIMIT_STAFF_WRITES_PER_MINUTE`, `RATE_LIMIT_ADMIN_WRITES_PER_MINUTE`, `RATE_LIMIT_READS_PER_MINUTE` | Requests per minute for each scope; defaults 30, 600, 120, 120, 60, and 300. |
| `HISTORY_DAYS`, `SESSION_DAYS`, `MAX_PARTY_SIZE` | Days of history for charts and the model check, session days, and the largest party per press; defaults 30, 7, and 10. |

## Register payments

The cafeteria has one register. Staff press **Payment done** in the staff console each time a customer pays; for a group paying together, set the party size first (it returns to 1 after each press, up to `MAX_PARTY_SIZE`). Each press carries an event id, so a retried request is counted once. **Undo last payment** removes your own latest payment within two minutes. The console also shows the estimated wait for someone entering now, people served today, and the last payment time. While that estimate is at or above the profile's long wait alert (10 minutes by default), a red long wait alert appears above the register; it clears by itself once the estimate drops. How payments check the estimate is described in [Wait model](#wait-model).

## What the apps tell people to do

The admin dashboard opens with **Right now**: the staffing in force, the next change of the day's plan, and short actions computed from the estimate and the plan. **Staff needed** is measured live: during service, the entries the door counter recorded in the last 15 minutes are carried 30 minutes ahead, and the fewest people at the counter and the register that keep 90% of those entrants under the long wait alert are shown (from 10 entries in the day). When that is more than the staff now, **Right now** says to add people now. It also says when a staffing change is under 15 minutes away (for example "At 12:00, in 8 min: Serving counter 2 to 4, Payment 1 to 2"), where to send one more person when the estimate reaches the long wait alert (the station whose step passes the fewest people with the staff now), when 20% more people than measured days lead to expect have come in so far, when the line runs at least 15% slower than usual, when far fewer entries than measured days lead to expect arrive (usually the door counter is not reporting), and when a plan saved by hand has fewer people than the measured suggestion. After closing it shows the next measured day's plan. With none of these it says everything is on plan. Below the numbers, **Today's plan** lists each half-hour with the people at the counter and the register, the expected and actual entries, and the wait 90% of customers should stay under; the current half-hour is highlighted. The staff console shows the staffing now, the next change, upcoming changes, and the long wait alert.

## Shift plan

**Admin → Shifts** holds the plan for one service date: rows of station (serving counter or payment), start, end, and staff (1 to 6), with no overlapping rows at a station. A station without a row keeps its usual staff from the cafeteria profile at that time.

With automatic staffing on (the default), today and later dates get an automatic plan the first time they are needed. For each half-hour from 11:30 to 15:00 it picks the fewest people at the serving counter and the register, never fewer than the usual staff, that keep 90% of that half-hour's customers under the long wait alert. Only measured door entries count: the customers expected that day are the median entries of earlier measured days of the same weekday (days with at least 50 entries), or of all measured days, and their spread over the half-hours comes from those days. Until the door counter has recorded a service day there is no automatic plan and no expected count; the usual staff apply. Customer counts typed into the profile are never used as an expectation. Eight random days of those arrivals, seeded by the date, are run through the wait model, because evenly spaced arrivals understate queues: in the virtual circuit, a plan built on them left 37% of Monday's 12:30 customers over a 10-minute alert, while the random-day plan kept every half-hour at or under 2.2% on Mondays and Thursdays. The Shifts page shows the suggestion per half-hour: people at the counter (and how they split between soup and side dish and the main dish), at the register, the expected entries, and the wait 90% stay under.

An automatic plan is stored for its date, so it does not change during the day. Saving a plan by hand replaces it for that date; **Use automatic plan** goes back. Saving the cafeteria profile, including turning automatic staffing off or on, drops the automatic plans from today on so they follow the new values. With automatic staffing off, a date without a saved plan uses the usual staff, and the page offers to copy the latest plan saved by hand. The wait estimate and, in simulation mode, the virtual circuit read the plan of the current day; live and simulation plans are kept apart. The model was simulated with extra staff only between 12:00 and 13:00 and at most two people on each step, so other plans still get an estimate but with a range warning. The IE's recommended plan S4 is three rows: serving counter 4 from 12:00 to 12:30, serving counter 3 from 12:30 to 13:00, and payment 2 from 12:00 to 12:30. Keep the plan up to date: if staff leave early or arrive late and the plan is not changed, the estimate is wrong in the same direction.

## Browser alerts and historical occupancy

Staff can opt in under **Today at the register**. Admins can opt in under **Browser alerts** in Settings. The same manifest and app icon are used when installing each app. Enable the browser's notification permission from that app origin. Use HTTPS or localhost for Web Push. Plain HTTP on a LAN IP can still use the register and admin tools.

Generate the VAPID settings with `python services/backend/vapid_keys.py <new-private-file-outside-the-repository> mailto:operator@example.com` in the backend Python environment. Copy the three settings into the ignored `.env` or `.env.production`. Keep the private key server-side and preserve the pair between deployments. Leave all three blank to disable push. `PUSH_POLL_SECONDS` defaults to 30 and `PUSH_COOLDOWN_MINUTES` defaults to 15.

The API sends a browser alert when the live model meets the profile's long-wait threshold during service and door entries were recorded in the last 15 minutes. It claims one delivery per high-wait episode and suppresses repeated episodes inside the cooldown. Simulation and browser demo data cannot trigger delivery. A subscription belongs to the signed-in browser session and becomes ineligible at sign-out, expiry, or removal of the staff role. Users can also unsubscribe from the app. The sender removes subscriptions rejected as gone and uses the browser's push service with a short message lifetime. The same-origin worker shows the notification and focuses or opens the app. Wait estimates, sensor measurements, and register payments use their existing data paths.

In **Patterns** in Admin, the existing arrivals grid counts door entries and the occupancy grid reports peak people inside per completed service hour. The opening and closing hours cover the part of the hour during service. To establish the live baseline, check that the room and doorway are empty, confirm it while the counter sends healthy heartbeats, and keep the counter and bridge connected. Reconfirm after a disconnect or health gap. An unverified baseline, incomplete hour, inconsistent crossings, or missing coverage yields `?`. A covered empty hour shows `0`. Live timestamps come from the directional crossing records tagged by the bridge. The virtual circuit supplies peaks from its simulated people-inside state, before sensor noise is applied, for complete hours in that run. Historical days use the latest recorded run for that date, and the current simulation day uses its active epoch. Missing simulated hours remain unavailable. The occupancy grids and alert settings do not change the wait calculation.

## Production run

Copy `.env.production.example` to `.env.production`. Set Google clients, `ADMIN_EMAILS`, `PUBLIC_ORIGINS`, and a random `SENSOR_TOKEN`. Start and stop with:

```bash
bun run start:prod
bun run stop:prod
```

The production project builds the two apps and stores data in `data-production/`. All ports bind to `127.0.0.1`; an HTTPS reverse proxy must publish the two app origins (for example `staff.` and `admin.` hosts) and forward each to its port. The API needs no public origin because every app proxies `/api/*` to it; the bridge reaches it locally or through your own secure tunnel. These commands do not provision DNS, TLS, or a server. Back up SQLite with its backup API or `VACUUM INTO` while running. See [integration compatibility](docs/integration-compatibility.md) for deploying with an older database and checking firmware wiring.

## Live data flow

1. Two HC-SR04 sensors at the cafeteria door detect the direction of each passage. The Arduino Nano sketch sends debounced entry and exit events over USB serial.
2. The bridge adds an event id and posts each event with the sensor token to `POST /api/observations`. FastAPI validates, deduplicates, and stores it with wall time. In simulation mode the virtual circuit replaces the serial port and posts entries to `POST /api/simulation/observations`.
3. The day's shift plan is the automatic plan, or one an admin saved in **Admin → Shifts**.
4. Staff press **Payment done** at the register; in simulation mode the virtual circuit posts payments to `POST /api/simulation/payments`.
5. Each dashboard and staff console request estimates the queueing time for someone entering now from today's entries and the plan ([Wait model](#wait-model)). With enough presses, today's pace of the line is fitted to the payments first and scales the service times ([Pace calibration](#pace-calibration-from-payment-done-presses)). Exits are stored but not used.
6. Payments matched first in, first out to the day's entries give measured waits, which **Admin → Model** compares with the estimates, with and without pace.
7. While the estimate is at or above the profile's long wait alert, the staff console and the admin dashboard show a long wait alert on their next refresh. It needs no setup and works in live and simulation mode.

## API reference

Open [Swagger UI](http://localhost:8080/docs) on the local API for schemas. Browsers call the API through their app's `/api` proxy.

| Method and route | Purpose | Access |
| --- | --- | --- |
| `GET /api/health` | API liveness | Public |
| `GET /api/config` | Cafeteria profile and data mode | Public |
| `GET /api/auth/session` | Current user and available sign-in methods | Public |
| `GET /api/auth/google/login`, `GET /api/auth/google/callback` | Google redirect sign-in | Public |
| `POST /api/auth/device/start`, `POST /api/auth/device/poll` | Google device sign-in | Public |
| `POST /api/auth/dev-login` | Email sign-in for automated tests | Only with `AUTH_DEV_LOGIN` |
| `POST /api/auth/logout` | End the session | Public |
| `GET /api/dashboard` | Today's entry counts, the wait estimate with its method, pace, and long wait flag, and hourly entries | Signed in |
| `POST /api/payments`, `POST /api/payments/undo`, `GET /api/payments/today` | Record a register payment (with party size), undo your latest within two minutes, today's register summary with the estimated wait | Staff |
| `GET /api/simulation` | Simulated clock and circuit status | Staff |
| `POST /api/simulation` | Speed, pause, restart day, next service day | Admin |
| `GET /api/simulation/clock` | Clock and the simulated day's shift plan for the virtual circuit | Sensor token |
| `POST /api/observations` | Door crossings from the sensor bridge, stamped with wall time | Sensor token |
| `POST /api/simulation/observations`, `POST /api/simulation/payments` | Entries (with simulated `recordedAt`) and register payments from the virtual circuit | Sensor token, simulation mode |
| `POST /api/admin/config` | Save the cafeteria profile | Admin |
| `GET /api/admin/shift-plan?date=`, `POST /api/admin/shift-plan` | Read the plan of a service date with its source and the automatic suggestion, or save a plan by hand | Admin |
| `POST /api/admin/shift-plan/auto` | Drop a date's saved plan so the automatic plan applies again | Admin |
| `GET /api/admin/model` | Estimates with and without pace against waits measured at the register, per half-hour, and the pay ratio | Admin |
| `GET /api/admin/users`, `POST /api/admin/users` | List people and set roles | Admin |

`/api/` errors are plain text: `400` invalid input, `401` sign-in or sensor token required, `403` role too low, `409` conflicting transition or mode, `503` missing configuration.

## Staff usability survey

Create a round in **Admin → Settings → Staff usability survey**. Both dates are inclusive in the cafeteria timezone, and rounds in the same mode cannot overlap. Staff can answer once per round before opening or at or after closing. **Later** dismisses the invitation for the remainder of the cafeteria day in the current browser. A different browser has its own dismissal state.

Live and simulation rounds are separate. Admin Settings reports the count and mean SUS score on a 0–100 scale. An unanswered round has no score. The API does not return individual answers, scores, or identities. An aggregate for a very small group can still reveal information about that group.

The questionnaire uses Demirkol and Şeneler (2018), [SUS-TR Table A.2](https://dergipark.org.tr/tr/download/article-file/570831#page=16), pp. 252–253, DOI `10.29217/uujss.495`.

## Wait model

The estimate answers "if I enter now, how many minutes will I queue?" for soup and side dish, main dish, and payment together, service excluded (service adds about 0.8 minutes). It comes from the Industrial Engineering hand-off of 29 Nov 2026 and needs only three inputs: the door entries of today, the day's shift plan, and the clock. The counters stay at the door; line-entrance and register counters are not needed.

1. A fluid queue passes today's entries through soup and side dish, the main dish, and payment at each step's staff divided by its mean service time, which gives a smooth-flow wait for someone entering now. The model has these three steps, so the serving counter's staff are split between its two: each extra person goes to the slower step (2 people: one each; 3: a second at the main dish; 4: two each), and one person alone shares their time between both.
2. Gradient boosting with monotone constraints (`services/backend/wait_model.joblib`) corrects that estimate from the entries in the last 15 and 30 minutes, entries since 11:30, the staff serving at each station, and the time. More entries never lower the estimate and more staff never raise it.

The model was trained on simulated days only. On held-out simulated days its mean absolute error is 0.50 minutes, which describes agreement with the simulation, not field accuracy, so the apps call it an estimated wait. It covers 11:30 to 15:00 only; outside that window the apps show no estimate. Inputs above the simulated range for the half-hour, or staffing never simulated then, still get an estimate with a range warning. It assumes everyone who enters queues within a short walk; people who come in only to sit with friends inflate the count. Entries before 11:30 count as 11:30. Exits are stored but never used: people leave after eating, so arrivals minus exits is not a queue.

### Pace calibration from Payment done presses

The largest error source is how fast the staff actually work: the service times were measured on one day, and a line that runs 25% slower than that makes the plain model's estimate about 13 minutes off on average in the simulation. Payment done presses show the real pace. The API fits today's cumulative payments against the fluid queue run at pace factors from 0.5 to 1.8 (1.2 means 20% faster than measured), weighting the last 40 minutes most, and the best factor scales the service times before the model runs. It refits when new entries or payments arrive and at least every two minutes. Factors within 6% of 1 are treated as 1. The trained model file itself does not change.

Not every entrant becomes a payment: presses are missed and some people enter without queueing. While the line is busy that looks the same as a slow line, so the share of entrants who end up paying (the pay ratio) is taken from earlier service days instead, where the line has emptied by closing time: the median of paid people divided by door entries over the last 10 days with at least 50 entries and 20 paid people. With that ratio, missed presses do not bias the pace, and people who enter without queueing are handled too, because running the line faster on all entries gives the same waits as removing the non-queuers.

Calibration starts once an earlier service day has at least 20 paid people, and applies while today has at least 20 paid people and the last press is under 10 minutes old; otherwise the plain model runs and **Admin → Model** says why. The first real day therefore runs without it, so press Payment done for every customer from the first day on. On 24 simulated days per case with true waits from the virtual circuit, the mean absolute error was:

| Case | Model only | With pace |
| --- | --- | --- |
| Staff at the measured pace | 0.45 min | 0.49 min |
| Staff 25% slower | 13.3 min | 3.2 min |
| Staff 15% faster | 4.0 min | 0.4 min |
| 10% of entrants do not queue | 2.7 min | 1.4 min |
| 5% of presses missed | 0.45 min | 1.05 min |

Counting the line as entries minus payments was also tried and rejected: with 5% of presses missed its error rose from 0.55 to 3.4 minutes, because the count drifts all day.

**Admin → Model** shows today's pace and pay ratio and checks both estimates against the register. Payments are matched first in, first out to the door entries of the same local day, so each paying person gives the time from their entry to the payment; waits over 180 minutes are dropped, and once the register has been idle for 3 minutes, entries from before the previous payment that are still unpaid are skipped, as are entries from more than 15 minutes before the day's first press. The measured wait minus the profile's total mean service time and its door to line walk (20 seconds by default) is compared with the estimate that person would have got at the door, with and without pace (refitted every 15 minutes of each day there), overall and per half-hour, for the last `HISTORY_DAYS` days. Closed days are computed once and cached; the API warms that cache when it starts. Missed presses and people who do not queue distort these measured waits too, so stopwatch pairs (door entry, payment exit) remain the reference. Model inputs, sources, and the validation plan are in [docs/wait-model.md](docs/wait-model.md).

## Sensor setup

Pins, thresholds, and timing are in `hardware/arduino/queuebrew_counter/config.h`:

| Sensor | TRIG | ECHO |
| --- | --- | --- |
| A, first along the entering path | D2 | D4 |
| B, second along the entering path | D3 | D5 |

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

The Playwright suite in `tests/e2e` starts FastAPI with a fresh temporary SQLite database and the two Next.js apps on ports 18080, 13000, and 13001, with development sign-in on. It covers every API route's access rules and initial state, sign-in gates and role refusals, demo isolation, the Payment done journey on a phone viewport (a group payment, undo, and retry deduplication), shift plan validation and editing, pace calibration from payments, the register check of the wait estimate and the long wait alert on the staff and admin pages in simulation mode, sensor token checks and deduplication, live entry counts, profile editing and role management, rate limits, and WCAG A/AA checks with phone-width overflow checks on the sign-in, staff, and admin settings, shift plan, and model pages.

```bash
python -m pip install -r services/backend/requirements.txt
bun install --frozen-lockfile
cd tests/e2e && bunx playwright install chromium && bun run test
```

When changing backend routes, update `coveredRoutes` in `tests/e2e/queue.spec.ts`; for new pages, update `coveredPages`. Bridge and virtual circuit unit tests run with `python -m unittest discover -s hardware/bridge -p "test_*.py" -v`. These checks do not verify Google sign-in against real Google accounts, physical sensor calibration, or the accuracy of the wait estimate in the real cafeteria.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs type checks and builds for the two apps, the Playwright suite, backend Ruff/syntax/import checks, bridge tests, dependency audits, and Docker image builds without publishing them.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Development exits with a missing bridge dependency | Install `hardware/bridge/requirements.txt` with the Python that runs `bun run dev`. Simulation mode does not need it. |
| A port is already allocated | Check for other services on 3000, 3001, and 8080; run `bun run dev:down`. |
| The phone cannot open the app | Use `bun run dev:lan`, the printed address, and the same network; allow the ports through the Windows firewall. |
| Google sign-in says the address cannot use the redirect flow | Open the app on localhost, add the origin to `PUBLIC_ORIGINS` and the OAuth client, or configure the device client. |
| The bridge reports a rejected sensor token | Use the same `SENSOR_TOKEN` for the API and the bridge. |
| Simulation shows "Virtual circuit not connected" | Keep `bun run dev` running, or run `bun run sensor:simulate` if the API runs elsewhere. |
| No estimate is shown | Estimates cover 11:30 to 15:00. Outside that window, or without `wait_model.joblib`, the dashboard says why. |
| The model check has no rows | It needs door entries and Payment done presses on the same day between 11:30 and 15:00 (or simulation mode). |
| **Line pace today** says Not yet | Calibration needs an earlier service day with at least 20 paid people, and 20 presses today with the last one under 10 minutes old. **Admin → Model** names the missing part. |

Inspect containers with `docker compose -f compose.yaml -f compose.dev.yaml logs --tail 100 api staff admin`.

## Validation still required

Google sign-in with real accounts, physical sensor calibration, and staff payment presses at the real register must be verified with the actual credentials and hardware. The wait estimate and its pace calibration have not been compared with real waits yet; their accuracy figures come from simulated days. The plan in [docs/wait-model.md](docs/wait-model.md) uses stopwatch pairs on several service days, checks on site whether everyone who enters joins the line, and watches whether staff press Payment done for every customer.

## Layout

```text
apps/staff/        Staff console (port 3000)
apps/admin/        Admin dashboard, model health, shift plan, settings, and simulation controls (port 3001)
apps/Dockerfile    Shared image for the two apps
packages/shared/   Staff console, sign-in, header, API helpers, profile types
services/backend/  FastAPI API, SQLite migrations, auth, simulation clock, shift plans, wait model, pace calibration
hardware/          Arduino firmware, serial bridge, and virtual circuit
tests/e2e/         Playwright suite
docs/              Wait model inputs, sources, pace calibration, and validation plan
```
