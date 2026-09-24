# Arena validation procedure

The application exports one row per measured service hour from `GET /api/arena.csv`. The file contains hourly arrival rate, measured mean service time, the recommended server count, and both QueueBrew wait estimates.

To compare QueueBrew with Arena when the Arena license/project is available:

1. Use one exported row per Arena replication run. Set Create interarrival time to `EXPO(3600 / arrival_rate_per_hour)` seconds.
2. Route entities through a Process module with a FIFO queue, Seize-Delay-Release, capacity equal to `recommended_servers`, and delay `EXPO(mean_service_seconds)`.
3. Record queue waiting time and run at least 10,000 arrivals after a warm-up period.
4. Compare Arena's mean queue wait with `mmc_wait_minutes` and `simulation_wait_minutes`. Preserve the row, Arena result, random seed, and absolute error in the course report.

The included Python discrete-event simulation is a local cross-check. Arena output cannot be claimed as validated until the exported real measurements have been run through the licensed Arena model.
