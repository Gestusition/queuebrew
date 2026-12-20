# QueueBrew CEN-2 laptop demonstration

Use Git, Bun 1.4.2, Python 3.12+, Docker Desktop with the Linux engine and Compose 2.23+, and current Chrome or Edge. Register the Google OAuth web callbacks `http://localhost:3000/api/auth/google/callback` and `http://localhost:3001/api/auth/google/callback`. If the OAuth client is in testing mode, authorize the demo accounts.

## Start on Windows

```powershell
git clone --branch feat/ahmed-cen2-final-integration --single-branch https://github.com/Gestusition/queuebrew.git queuebrew-cen2-demo
Set-Location queuebrew-cen2-demo
bun install --frozen-lockfile
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Set `SQLITE_DATA_DIR=./data/cen2-demo`, `FRONTEND_ORIGIN=http://localhost:3001`, `AUTH_DEV_LOGIN=false`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ADMIN_EMAILS` and an unquoted private `SENSOR_TOKEN` in the ignored `.env`.

```powershell
docker compose -p queuebrew-cen2-demo -f compose.yaml up -d --build
Invoke-RestMethod http://127.0.0.1:8080/api/health
Start-Process http://localhost:3001
Start-Process http://localhost:3000
```

Sign into [Admin](http://localhost:3001) with a seeded admin. To demonstrate a separate [Staff](http://localhost:3000) account, open Staff in a separate browser profile because both localhost ports share the session cookie in the same profile. Sign in once in the Staff profile, assign Staff in Admin Settings from the admin profile, then reload Staff. To rehearse without OAuth or Docker, install the backend and bridge Python requirements and run `bunx playwright install chromium` and `bun run test --headed` from `tests/e2e`. The suite starts isolated services on ports 13000, 13001 and 18080 with test sign-in and a temporary database.

## Demonstration route

1. **KPIs.** Open Admin → KPIs, choose the synthetic service date after the replay below, and show targets, wait, payment, coverage and staffing measures. Point out unavailable measurements and the data mode.
2. **S0–S5.** Open Admin → Model → Arena and scenario comparison. Compare S0 and S4 to show the different tally windows. Compare S1 and S4 to show a compatible Arena comparison and additional staff-minutes.
3. **Recorded-arrival what-if.** Open Admin → Shifts → Plan comparison. Follow the replay example below.
4. **Arena comparison.** In the Model panel show **S4 Arena versus the IE v2b model**, covering the supplied means, sample sizes and uncertainty. These are supplied simulation results.
5. **SUS and tasks.** Follow the survey rehearsal below. Open the [Turkish study sheet](cen3-staff-session-tr.md) and [timing sheet](templates/cen3-task-timing-tr.md), then record a practice attempt with the admin timed-task recorder.
6. **Web Push and PWA.** Follow the browser alert setup below. Show browser installation and opt-in on the chosen origin.
7. **Occupancy.** Open Admin → Patterns → Historical occupancy after the replay. Read the simulated peaks beside the arrivals grid. A confirmed zero displays as 0. A window without coverage displays `?`.
8. **Shift plan.** In Admin → Shifts select the service date and save serving-counter and register rows. Show the actual staffing section. **Change staff now** on Dashboard records actual staffing. Final confirmation is available after the cafeteria day ends.
9. **M/M/c.** Open Admin → Model → Analytical What-if. Use 30 arrivals/hour, mean service of 60 seconds, and one server. Calculate to see 1 minute of queue wait and 50% utilization. Change the arrival rate to 60 to see the unstable result.

## Rehearse an outside-service survey

In Admin Settings enable simulation, pause and **Restart day**. With the default profile, the clock starts at 11:30. Temporarily move the opening time in **Cafeteria profile** to 12:30. In **Staff usability survey**, create a round for the displayed simulation date. Open Staff as eligible staff, start the survey, and use synthetic responses for the demo. Show the admin aggregate. Restore the original opening time and restart the simulation day before replaying. See the [offline protocol](report4-offline-analysis.md) for anonymous field collection and form versions.

## Replay and simulated occupancy

Keep the serial bridge and virtual circuit stopped for this controlled example. Use the default 11:30 opening. Enable simulation, pause, and restart the day. Run these commands without printing the token.

```powershell
$demoLine = Get-Content .env | Where-Object { $_ -match '^SENSOR_TOKEN=.+$' } | Select-Object -First 1
if (-not $demoLine) { throw 'Set the demo SENSOR_TOKEN in .env.' }
$demoHeaders = @{ 'X-Sensor-Token' = $demoLine.Substring('SENSOR_TOKEN='.Length) }
$demoApi = 'http://127.0.0.1:8080/api'
$opening = Invoke-RestMethod "$demoApi/simulation/clock" -Headers $demoHeaders
if (-not $opening.paused -or $opening.localClock.Substring(11, 5) -ne '11:30') { throw 'Pause and restart the day at 11:30 first.' }
$batch = @{
    eventId = [guid]::NewGuid().ToString()
    simulationEpoch = $opening.epoch
    entries = @(@{ recordedAt = $opening.clock; arrivals = 5 })
} | ConvertTo-Json -Depth 5
Invoke-RestMethod "$demoApi/simulation/observations" -Method Post -Headers $demoHeaders -ContentType 'application/json' -Body $batch
```

Resume at 300x. Pause between 13:00 and 13:59 of the same day. Run the remaining commands in the same terminal.

```powershell
$later = Invoke-RestMethod "$demoApi/simulation/clock" -Headers $demoHeaders
if (-not $later.paused -or $later.epoch -ne $opening.epoch -or $later.localClock.Substring(11, 2) -ne '13') { throw 'Pause from 13:00 through 13:59 in the same run.' }
$demoDate = $later.localClock.Substring(0, 10)
$demoOffset = $later.localClock.Substring($later.localClock.Length - 6)
$batch = @{
    eventId = [guid]::NewGuid().ToString()
    simulationEpoch = $later.epoch
    entries = @(
        @{ recordedAt = ('{0}T11:55:00{1}' -f $demoDate, $demoOffset); arrivals = 0; departures = 5 },
        @{ recordedAt = ('{0}T12:10:00{1}' -f $demoDate, $demoOffset); arrivals = 7 },
        @{ recordedAt = ('{0}T12:45:00{1}' -f $demoDate, $demoOffset); arrivals = 0; departures = 7 }
    )
} | ConvertTo-Json -Depth 5
Invoke-RestMethod "$demoApi/simulation/observations" -Method Post -Headers $demoHeaders -ContentType 'application/json' -Body $batch
$peaks = @{
    simulationEpoch = $later.epoch
    hours = @(
        @{ start = ('{0}T11:30:00{1}' -f $demoDate, $demoOffset); through = ('{0}T12:00:00{1}' -f $demoDate, $demoOffset); peakPeople = 5 },
        @{ start = ('{0}T12:00:00{1}' -f $demoDate, $demoOffset); through = ('{0}T13:00:00{1}' -f $demoDate, $demoOffset); peakPeople = 7 }
    )
} | ConvertTo-Json -Depth 5
Invoke-RestMethod "$demoApi/simulation/occupancy" -Method Post -Headers $demoHeaders -ContentType 'application/json' -Body $peaks
```

In Plan comparison, set 12:00–12:30 to two serving staff and one cashier in the first candidate and four serving staff and two cashiers in the second. Keep other intervals equal. With the cutoff blank, expect 12 recorded entries. With **As of (local time)** set to 12:20, expect 5 because the second batch became available after 13:00. Compare candidates and download the anonymous CSV for both cutoffs. In Patterns, show the synthetic peaks of 5 and 7.

For a separate virtual-circuit run, install `python -m pip install -r hardware/bridge/requirements.txt`. Set `$env:SENSOR_TOKEN = $demoHeaders['X-Sensor-Token']` and `$env:QUEUEBREW_API_URL = 'http://127.0.0.1:8080'`, then run `bun run sensor:simulate`. Restart the simulation day before resuming so the circuit uses a new run. Stop it with Ctrl+C.

## Browser alerts and PWA

Install `python -m pip install -r services/backend/requirements.txt`. Generate new VAPID settings outside the repository with a contact email you control.

```powershell
$demoVapidFile = Join-Path $env:LOCALAPPDATA ('queuebrew-demo-vapid-' + [guid]::NewGuid() + '.env')
python services/backend/vapid_keys.py $demoVapidFile 'mailto:demo-operator@example.com'
notepad $demoVapidFile
```

Copy the three VAPID values to `.env` and run `docker compose -p queuebrew-cen2-demo -f compose.yaml up -d --force-recreate api`. Open the desired origin in Chrome or Edge on localhost or HTTPS. Use the browser installation menu if offered. In Staff or Admin Settings, open **Browser alerts**, enable alerts, grant permission and reload to check persistence. Disable and re-enable to show the subscription lifecycle. The browser suite verifies the service worker with a synthetic payload and mocked display. Actual provider and device delivery requires a separate live service test with recent real arrivals, a wait above the configured threshold and device permissions. Alerts operate in live mode. Staff and Admin have separate origins.

## Troubleshooting and shutdown

- For startup failures, check `docker compose -p queuebrew-cen2-demo -f compose.yaml ps` and `docker compose -p queuebrew-cen2-demo -f compose.yaml logs api staff admin`. Check Docker Desktop and ports 3000, 3001 and 8080.
- For sign-in failures, verify the exact callback and role. For a missing survey, verify the round date, mode, role and service window.
- For empty replay or occupancy, verify the mode, service date, epoch, cutoff and whether the occupancy window has completed. Leave browser Demo mode off for the recorded replay.
- For notification problems, check the VAPID configuration, localhost or HTTPS, browser permissions, the worker and operating-system permissions.
- Stop the simulator with Ctrl+C, then run `docker compose -p queuebrew-cen2-demo -f compose.yaml down`. The data directory stays intact. Review the [migration notes](integration-compatibility.md) before using an existing database. Keep field data and credentials outside Git.
