# QueueBrew

QueueBrew is a cafeteria queue monitoring and AI-assisted capacity planning system. It uses real arrival and departure counts to show the current queue, estimate waiting times, and recommend staffing levels for upcoming hours.

## Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Runtime | [Bun](https://bun.sh/) 1.4.2 | JavaScript and TypeScript runtime and package manager |
| Monorepo | Bun workspaces + [Turborepo](https://turbo.build/) 2.10 | Manages the web app and shared TypeScript packages |
| Frontend | [Next.js](https://nextjs.org/) 16 (App Router), React 19, TypeScript 5.9 | Web dashboard for students and cafeteria staff |
| Styling and UI | [Tailwind CSS](https://tailwindcss.com/) v4, [shadcn/ui](https://ui.shadcn.com/) | Responsive interface and reusable components |
| Icons | [Lucide](https://lucide.dev/) + [Phosphor](https://phosphoricons.com/) | Interface icons |
| Primary backend | Go + [Chi](https://github.com/go-chi/chi) | REST API and WebSocket connection for live queue updates |
| Database | PostgreSQL 17 + [Drizzle ORM](https://orm.drizzle.team/) 0.45 | Persistent storage; Drizzle manages the TypeScript-side schema and migrations, while the Go API accesses PostgreSQL through [pgx](https://github.com/jackc/pgx) |
| Validation | [Zod](https://zod.dev/) v4 | Runtime validation for TypeScript inputs and shared schemas |
| AI prediction service | Python + [FastAPI](https://fastapi.tiangolo.com/) | Serves waiting-time predictions and staffing recommendations; supports scheduled model retraining |
| Modeling and simulation | Python, pandas, scikit-learn | Queue simulation and regression-based wait-time prediction |
| Data collection | Arduino Nano with HC-SR04 sensors or an entry/exit counter | Counts people entering and leaving the cafeteria |
| Device connectivity | Wi-Fi | Sends sensor counts to the backend |
| Live updates | WebSocket | Streams current queue length and estimated wait time to the dashboard |
| Notifications | Web Push | Notifies staff about high demand and suggested staffing changes |
| Charts | Recharts | Displays live and historical occupancy and wait-time trends |
| Local deployment | Docker Compose | Runs the web app, Go API, FastAPI service, and PostgreSQL together |

## How It Works

1. Sensors or a counter report cafeteria entry and exit counts.
2. The Go API validates and stores incoming observations in PostgreSQL.
3. The API broadcasts live queue updates to the dashboard over WebSocket.
4. The FastAPI service uses recent and historical data to estimate waiting times and forecast demand.
5. Queue simulations and predictions inform staffing recommendations for upcoming hours.
6. The dashboard presents current conditions, predictions, and historical trends; Web Push can notify staff when action is recommended.

## Architecture Note

Go with Chi is the primary application backend. FastAPI is a separate model-serving service used for prediction and scheduled retraining. The AI feature focuses on forecasting and capacity planning; it does not require a conversational assistant. Drizzle is used by the TypeScript workspace for schema and migration management, and the Go API uses pgx for PostgreSQL queries.