# QueueBrew

QueueBrew collects cafeteria arrivals and service measurements, displays the live queue, issues student tickets, predicts waiting time, and recommends staffing for busy hours.

## Run locally

Install Bun 1.4.2 and Docker Desktop. Start Docker Desktop, then run from the repository root:

```bash
bun run dev
```

This builds and starts PostgreSQL, the Go API, the FastAPI model service, and the Next.js app. Open [http://localhost:3000](http://localhost:3000). A new live database starts empty. Migration `003` removes sample rows created by earlier versions. To present sample data, open **Settings → Enable demo mode**. Sample data is generated in the browser and never written to PostgreSQL or sent to the model.

The student ticket app is at [http://localhost:3000/ticket](http://localhost:3000/ticket). The staff console is at [http://localhost:3000/staff](http://localhost:3000/staff). Local development keys are `queuebrew-local-sensor` and `queuebrew-local-staff`; production refuses those values.

## Ticket behavior

The browser displays one active ticket at a time. While a ticket is **waiting**, its holder can cancel it and take another. After it is **called**, staff complete the service in `/staff`; the **Take another ticket** button then appears. This is a per-browser display rule, not proof of a person's identity across devices. Ticket position comes from issued tickets. The separate **Current queue** sensor count shows `—` until the physical counter supplies readings.

## Production run

Copy `.env.production.example` to `.env.production`. Set a URL-safe PostgreSQL password, separate random sensor and staff keys of at least 32 characters, Pushover credentials, and VAPID keys. Generate the VAPID pair with:

```bash
bun run vapid:generate
```

Save the printed private key only in the ignored `.env.production` file, and replace the example VAPID subject with a real email address or HTTPS contact URL. Start the production image with:

```bash
bun run start:prod
```

The production Compose project uses its own `queuebrew-prod` database volume and serves the built Next.js app. Put an HTTPS reverse proxy in front of it for browser push notifications and PWA installation. PostgreSQL, the API, and the model service stay on the Compose network.

## Live data flow

1. Two HC-SR04 sensors detect order through a doorway. The Arduino Nano sketch sends debounced directional events over USB serial.
2. The Python bridge adds an event id and posts each event to `POST /api/observations`. The Go API requires a sensor key and deduplicates retries.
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

The instructor's table names **SQLite**. This repository keeps **PostgreSQL 17**, as selected for QueueBrew; that is a database-choice difference if the course requires SQLite exactly.

## Validation still required

Physical sensor calibration, actual Pushover/Web Push delivery, and the Arena comparison must be verified when the hardware, credentials, and Arena are available. Production Web Push requires HTTPS. The CSV export and simulation inputs are prepared for the Arena comparison.

Arena's comparison procedure and CSV field mapping are in [docs/arena-validation.md](docs/arena-validation.md).

## Layout

```text
apps/web/       Dashboard, ticket PWA, staff console, and API proxy
services/api/   Go REST API, data ingestion, tickets, and notifications
services/ai/    FastAPI wait model, M/M/c, and discrete-event simulation
hardware/       Arduino firmware and serial bridge
db/             PostgreSQL schema and versioned SQL migrations
docs/           Arena validation procedure
compose.yaml    Local development
compose.production.yaml  Production image and secret requirements
```
