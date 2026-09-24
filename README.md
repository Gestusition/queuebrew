# QueueBrew

QueueBrew is a cafeteria queue monitoring and AI-assisted capacity planning system. It uses real arrival and departure counts to show the current queue, estimate waiting times, and recommend staffing levels for upcoming hours.

## Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Primary backend | Go with Chi or Gin | REST API and WebSocket connection for live queue updates |
| AI prediction service | Python with FastAPI | Serves waiting-time predictions and staffing recommendations; supports scheduled model retraining |
| Frontend | Next.js, React, TypeScript | Web dashboard for students and cafeteria staff |
| Database | PostgreSQL | Stores sensor readings, queue observations, predictions, and staffing recommendations |
| Data collection | Arduino Nano with HC-SR04 sensors or an entry/exit counter | Counts people entering and leaving the cafeteria |
| Device connectivity | Wi-Fi | Sends sensor counts to the backend |
| Modeling and simulation | Python, pandas, scikit-learn | Queue simulation and regression-based wait-time prediction |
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

Go is the main application backend. FastAPI is a separate model-serving service used for prediction and scheduled retraining. The AI feature focuses on forecasting and capacity planning; it does not require a conversational assistant.