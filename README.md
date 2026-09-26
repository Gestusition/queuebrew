# QueueBrew

![CI](../../actions/workflows/ci.yml/badge.svg)

QueueBrew collects cafeteria arrivals and service measurements, displays the live queue, issues student tickets, predicts waiting time, and recommends staffing for busy hours.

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

Keep this command running while developing. Compose Watch syncs web edits into the container so Next.js can update the open page, restarts the API after backend edits, and rebuilds containers after dependency changes. When upgrading from the previous development command, run `bun run dev:down` and start `bun run dev` once to activate Watch. The development override is not used by `bun run start:prod`.

The same command also starts the USB sensor bridge on the host and reloads it after Python edits. With no card attached it prints `No card detected. Waiting to plug in...` once and checks silently for a connection. A single Arduino-compatible USB port is selected automatically; set `SERIAL_PORT` if the port is not recognized or multiple candidates exist. USB adapter identification is not proof of the board model. Plugging in or unplugging a card does not stop the web app or API. Stop the development command with Ctrl+C to close the bridge and containers; SQLite data is preserved.

This starts the Next.js app and one FastAPI backend on port 8080. FastAPI creates and migrates the single SQLite file at `data/queuebrew.sqlite3`. Open [http://localhost:3000](http://localhost:3000). A new database starts empty; existing data stays in the SQLite file between restarts. To present sample data, open **Settings → Enable demo mode**. Sample data is generated in the browser and never written to SQLite or sent to the model.

The student ticket app is at [http://localhost:3000/ticket](http://localhost:3000/ticket). The staff console is at [http://localhost:3000/staff](http://localhost:3000/staff). Local development keys are `queuebrew-local-sensor` and `queuebrew-local-staff`; production refuses those values.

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

## Live data flow

1. Two HC-SR04 sensors detect order through a doorway. The Arduino Nano sketch sends debounced directional events over USB serial.
2. The Python bridge adds an event id and posts each event directly to FastAPI's `POST /api/observations`. FastAPI requires a sensor key and deduplicates retries.
3. Students take a ticket, choose a menu category, view their place in line, and can opt in to a turn notification. Staff call and complete tickets in the staff console.
4. Ticket timestamps provide actual waiting and service durations. The serial sensor stream supplies measured arrival and departure rates.
5. FastAPI retrains every minute on non-demo measurements. It reports held-out MAE after enough measured waits arrive; M/M/c can provide a wait estimate once arrival and service rates exist.
6. The planner tests staffing counts with M/M/c and a seeded discrete-event simulation, then groups hourly recommendations into shift blocks. Pushover sends occupancy alerts; Web Push sends ticket turn alerts.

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

## Instructor coverage

| Requirement | Implementation | Verification status |
| --- | --- | --- |
| Real arrival and service data | Arduino/HC-SR04 directional counter, authenticated serial bridge, service times from completed tickets | API flow checked; physical sensor calibration pending |
| Queue model and Arena simulation | M/M/c calculation and discrete-event simulation; `/api/arena.csv` exports measured hourly inputs and results | Python/CSV path checked; an actual Arena run is pending |
| Wait prediction and staff planning | Day, hour, queue size, and menu-category features; scheduled linear / gradient-boosted model; M/M/c fallback; grouped shift blocks | Code and local flow checked; accuracy with real cafeteria data pending |
| Live ticketing app | Student tickets, staff call/complete/cancel actions, and five-second queue polling | Local ticket flow checked |
| Error monitoring and notifications | Held-out MAE, Pushover occupancy alerts, Web Push turn alerts, installable PWA shell | MAE flow checked; real notification delivery pending |
| Historical visualization | Live-only occupancy heat map and service-period breakdown | Interface checked; real sensor history pending |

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
