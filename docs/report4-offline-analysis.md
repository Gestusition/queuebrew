# Offline field and usability analysis

The offline tools run on local files in an approved environment with the pinned backend dependencies installed. Keep real data and reports out of Git. Use synthetic fixtures in class demos.

1. Export anonymous arrival history from the matching service date in Shifts. Fill a separate copy of the blank field-observation CSV under `docs/templates/`. Use explicit UTC offsets, unique anonymous sample codes, and only mark coverage or queue participation as confirmed when directly observed. Use the dated staffing plan for the same sample.
2. Prepare a JSON array of current `ShiftRow` objects and use the cafeteria profile from the observation period. Run the command below with a **new** report destination. Add `--synthetic` only for fixtures.

```powershell
py -3.13 scripts/validate_ie_waits.py --entries .\anonymous-arrivals.csv --samples .\field-samples.csv --date 2026-12-01 --profile .\approved-profile.json --plan .\observed-shifts.json --output .\new-wait-report.json
```

The report separates entry-to-payment time from adjusted queue time and predicted queue wait, summarizes MAE, RMSE, signed bias and the adjusted share within five minutes, and records exclusions. It uses the supplied IE model without further training. Each matched entrance is used once and a predictor sees only entries available by the sample time. A single-day sample does not establish field accuracy at other dates or menus.

For usability, record your Task 7 elapsed milliseconds and convert them to seconds when completing the blank task sheet. Keep outcome or assistance labels with anonymous codes and treat incomplete and stopped attempts separately. Use the in-app Turkish SUS workflow for questionnaires. The [Turkish facilitator and participant sheet](cen3-staff-session-tr.md), [printable timing sheet](templates/cen3-task-timing-tr.md), and [anonymous task CSV](templates/report4-usability-tasks.csv) are included for the same four tasks. Record which questionnaire wording was used and keep scores from different forms separate.

```powershell
py -3.13 scripts/summarize_cen3_tasks.py .\anonymous-task-sheet.csv
```

The task report includes per-task attempt totals, unassisted completion rate and separate medians for unassisted and assisted attempts. It omits participant codes.
