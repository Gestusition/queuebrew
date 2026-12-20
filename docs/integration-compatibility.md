# QueueBrew integration compatibility

## SQLite delivery database

The delivery schema is the consolidated sequence `001_schema.sql` through `018_occupancy_history.sql`. The API checks migration history before executing any migrations. A database with the shared history through 006 can follow the consolidated sequence, as can databases already at 016 or 017. Use the SQLite backup API to make a consistent copy before rehearsing a deployment upgrade. [SQLite backup reference](https://www.sqlite.org/backup.html)

The Ahmed-work fork uses `007_shift_planning.sql` and `008_field_readiness.sql`. Its `shift_plans.plan_json` stores three separate staffing schedules, including soup and main. The integrated `shift_plans.plan` is a list of serving-counter and register intervals. Integrated migration 007 removes the older derived `observations.occupancy` and retains raw directional crossings. Ahmed-work adds `simulation_epoch` and `captured_at` in its 007 and 008. The consolidated schema adds those columns and `available_at` once, in 016. Integrated 015 and 018 establish their own coverage and occupancy-baseline records.

### Preserve legacy data before any transfer

1. Keep the original Ahmed-work database with its matching checkout. Use the SQLite backup API to copy it into a new private file outside the repository. For example, open the source with Python `sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)` and call `source_db.backup(archive_db)` on a separately opened destination. Choose a new destination path because the backup API replaces destination contents.
2. Check `PRAGMA integrity_check` and `PRAGMA foreign_key_check` on the archive. Record the migration filenames and row counts for observations, payments, plans, and staffing data in the private review. Keep that complete archive, including legacy occupancy values and staffing plans.
3. Rehearse application startup with a copy of the canonical database or with a new empty database. Startup refuses the incompatible fork history before applying migrations. Never resolve that refusal by editing migration records, copying legacy migrations into the delivery branch, dropping overlapping columns, or retroactively editing an applied migration.
4. If legacy data is needed for delivery, agree on a selective transfer on copies first. Review raw live crossing timestamps, directions, and event IDs, and reconcile any IDs already present in the canonical database. Check payment party sizes, dates and IDs separately. Retain unclassified or conflicting rows in the archive and report their counts. Treat legacy simulation rows without verified availability as archived material. Keep occupancy samples and legacy coverage for review until there is evidence for the delivery schema's baseline and stream requirements. Review the serving-counter mapping for each three-station plan and actual staffing record before recreating it. Transfer only explicitly approved records and compare source, accepted, duplicate, and excluded counts before replacing any delivery database.

Phase 3 rehearsed the backup and rejection paths on disposable fixtures. The original local databases stayed outside the verification run.

## Selected API contracts

Use the integrated providers below and their matching frontend or bridge callers. The older management routers and payloads remain reference material in Ahmed-work.

| Endpoint or type | Integrated provider and consumer |
| --- | --- |
| `GET /api/admin/kpis` | `kpis.py` returns mode, thresholds, and daily rows to `DailyKpis.tsx`. `ArrivalCoverage.tsx` uses the separate coverage KPI endpoint. |
| `GET /api/admin/ie-evaluation` | `arena_evaluation.py` serves the validated supplied artifact used by `ArenaEvaluation.tsx` for S0–S5 and the Arena/IE comparison. |
| `POST /api/admin/analytical-what-if` | `analytical.py` and `AnalyticalWhatIf.tsx` use the same selected-result and suggested-server contract. |
| `POST /api/admin/shift-plan/compare` and `GET /api/admin/entry-history/{service_date}.csv` | Both use the same date, cutoff, mode, and epoch selection. `ShiftPlanComparison.tsx` sends the optional local cutoff to both. |
| `POST /api/observations/heartbeat` | The sensor-token-protected live handler in `counter_coverage.py` accepts `{ streamId }` from the integrated serial bridge. Virtual observations send `simulationEpoch` with their batches to the simulation route. |
| `GET/POST /api/admin/shift-plan` | `shifts.py` and the integrated editors use dated `ShiftRow` lists containing `station`, `start`, `end`, and `staff`. The stations are `serving` and `payment`. Actual and planned records have their existing separate operations. |
| `HeatCell` and `OccupancyCell` | `GET /api/dashboard` returns arrival counts as `entries` for the original Patterns grid. `GET /api/admin/occupancy` returns `peakPeople` or null for the occupancy grid. |

The local integration includes the contributions from PRs #20–#27, the Turkish SUS workflow and existing task sheet, staffing utilization, coverage KPIs, and historical replay. For the staff study, pair the timed-task recorder with the existing [task evaluation CSV](templates/report4-usability-tasks.csv) and [offline protocol](report4-offline-analysis.md). Use the serving counter and register labels in the current Shifts editor.

## Firmware and bridge

Both inspected sketches emit directional crossing JSON and a separate boolean heartbeat at 115200 baud. The integrated bridge adds an event ID, capture timestamp, and current stream ID to each accepted crossing. It sends only the stream ID in heartbeat requests. An unhealthy heartbeat, serial reconnect, or skipped event starts a new stream. The API also starts a new coverage span after a gap above 10 seconds.

| Setting | Integrated sketch | Ahmed-work working sketch |
| --- | --- | --- |
| Sensor A trigger / echo | D2 / D4 | D2 / D3 |
| Sensor B trigger / echo | D3 / D5 | D4 / D5 |
| Heartbeat | Every 3 seconds and when health changes | Every 4 seconds |
| Required age of healthy echo | Below 1 second | Below 2 seconds |

The integrated sketch and bridge use matching message formats and timing. The Ahmed-work message format is also parsable by the integrated bridge. Confirm the actual trigger and echo leads, sensor order along the direction of entry, common ground, the baud rate, and the Nano firmware currently flashed before selecting pins. Then check calibration with an empty doorway, a known number of crossings in each direction, a one-sensor fault, and a USB reconnect. Confirm loss of coverage and a new empty-room baseline after recovery. Software tests cover protocol handling. The installation still needs on-site verification.
