# QueueBrew

QueueBrew monitors a cafeteria queue from entry and exit counts, estimates waiting time, and recommends staffing for the next hour. The dashboard includes a historical occupancy heat map and a prediction-error indicator for presenting model quality.

## Run locally

Install [Bun 1.4.2](https://bun.sh/) and [Docker Desktop](https://www.docker.com/products/docker-desktop/), then start Docker Desktop. From the repository root, run:

```bash
bun run dev
```

This single command builds and starts PostgreSQL, the Go API, the FastAPI prediction service, and the Next.js dashboard. Open [http://localhost:3000](http://localhost:3000). Press Ctrl+C to stop the foreground process; use `bun run dev:down` to stop the containers.

The database starts with demonstration observations so the dashboard is useful before sensors are connected. Docker Compose retains the database in a named volume. Set `PUSHOVER_APP_TOKEN` and `PUSHOVER_USER_KEY` in a local `.env` file to enable Pushover; without them, the dashboard and recommendation flow still work, and no external notification is sent.

## Technology stack

| Layer | Choice | Role |
| --- | --- | --- |
| Frontend | Bun 1.4.2, Next.js 16, React 19, TypeScript, Tailwind CSS v4, Lucide and Phosphor icons | Student and staff dashboard |
| API | Go, Chi, pgx | Sensor ingestion and dashboard data |
| Database | PostgreSQL 17, versioned SQL migrations | Single source of truth for observations and measured waits |
| Prediction service | Python, FastAPI, scikit-learn | Wait-time regression, staffing suggestion, scheduled retraining, and validation error |
| Notifications | Pushover | Optional high-demand alerts for staff |
| Local orchestration | Docker Compose, started by `bun run dev` | Starts the complete project with one command |

The Go API owns observation writes and uses pgx for database queries. Plain SQL migrations replace Drizzle so the schema has one owner. FastAPI reads observations to train and serve the prediction model; it is not a conversational assistant. The web app consumes the Go API and does not connect to PostgreSQL directly. The frontend refreshes the dashboard every five seconds.

The desktop dashboard uses four metric cards, a 30-day queue chart, and a service-period breakdown. The bottom navigation opens a seven-day occupancy heat map and a model-health view with validation error and Pushover status.

## Data flow

1. Entry and exit sensors send counts to `POST /api/observations` on the Go API. A manual counter can use the same endpoint.
2. Go saves observations in PostgreSQL and computes current occupancy.
3. FastAPI retrains periodically on measured waits and returns a wait estimate, staffing suggestion, and held-out validation mean absolute error.
4. The dashboard shows a 30-day queue chart and service-period summary; the Patterns and Model views show the seven-day heat map, model error, and recommendations.
5. When Pushover keys are configured, the API sends a rate-limited high-demand notification.

Example manual observation:

```bash
curl -X POST http://localhost:8080/api/observations \
  -H "Content-Type: application/json" \
  -d '{"arrivals":5,"departures":2,"observedWaitMinutes":24}'
```

The planned sensor hardware is an Arduino Nano with two HC-SR04 sensors and Wi-Fi transfer, or another directional entry/exit counter. Physical sensor integration is the next stage; the current repository runs with demonstration data.

## Project layout

```text
apps/web/       Next.js dashboard
services/api/   Go API
services/ai/    FastAPI model service
db/             PostgreSQL schema and demonstration data
compose.yaml    Complete local environment
```
