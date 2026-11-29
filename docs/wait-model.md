# Wait model

QueueBrew's wait estimate comes from the Industrial Engineering hand-off `ie_wait_time_model_v3` (model version 2b, 29 Nov 2026; v3 corrects a report reference and ships the same model file as v2). The application uses its trained model file unchanged (`services/backend/wait_model.joblib`) and reimplements its feature calculation in `services/backend/wait_model.py`. On 132 random days, clocks, and shift plans, that code gave the same estimates as the hand-off's `predict_wait`, differences 0.0 minutes. The hand-off's Arena models, reports, simulation code, and training data stay with the Industrial Engineering team and are not in this repository.

## What it predicts

The estimate is the total queueing time, in minutes, of a customer who enters the cafeteria now: waiting at soup and rice, at the main dish, and at the payment desk, added together. Service time is not included; it adds about 0.8 minutes on average.

## Inputs

| Input | Source in QueueBrew |
| --- | --- |
| Clock | Server time, or the simulated clock in simulation mode. Only 11:30 to 15:00 is supported. |
| Door entries today | `observations.arrivals` of the active source since local midnight. Exits are stored but not used. |
| Shift plan | `shift_plans` for the local date and data mode, entered in **Admin → Shifts**. A station without a row keeps its usual staff from the profile (one per station by default). |
| Mean service times | The three stations of the cafeteria profile. The defaults are the 27 Nov 2026 measurements. |

From these, `wait_model.py` computes the model features: minutes since 11:30, entries in the last 15 and 30 minutes, entries since 11:30, staff at each station now, and the fluid estimate. The fluid estimate passes the entries through the three stations in 0.1-minute steps at `staff / mean service time` and gives the extra time the new customer needs to get through. Gradient boosting (scikit-learn `HistGradientBoostingRegressor`, monotone constraints) corrects it. Changing a station's mean service time in the profile changes the fluid estimate; the learned correction was trained with the measured means.

## Measured and assumed inputs

Sources are marked **M** for measured by the project team, **C** for information from the cafeteria manager, and **A** for a modelling assumption.

- **M:** Service times on 27 Nov 2026, 11:30 to 15:00, phone stopwatch, 50 customers per station, whole seconds, from the start of serving until the customer takes the item. Soup 6.10 s (standard deviation 1.42), rice and pasta 8.72 s (2.28), main dish 19.26 s (4.00, wet and dry dishes pooled), payment 13.62 s (6.85). Soup and rice are served by one person, so that station is 14.82 s. One day and one menu.
- **C:** Daily customers 500 Monday to Wednesday, 450 Thursday, 400 Friday, from kitchen production rather than a count at the line; arrival shares 100, 200, 100, 60, 30, and 10 per half-hour from 11:30 (the last covers 14:00 to 15:00); one person per station today (soup and rice, main dish, payment). From 14:00 to 15:00 the staff take their meal break and one person serves the few customers who come; tea breaks are before 11:30. Service runs 11:30 to 15:00.
- **A:** A serial line with FIFO queues, no balking, staff who all work at the same speed, and no breaks; Poisson arrivals with a rate constant within each interval; an empty line at 11:30; a staff member who leaves finishes the current customer; everyone who enters goes to the line shortly after.

## Staffing scenarios

Average day of 470 customers. S0 is from the Python replica; S1 to S5 are from the team's Arena runs.

| Plan | Change from one staff member per station | Extra staff-minutes | Average wait (min) | Waiting over 5 min |
| --- | --- | --- | --- | --- |
| S0 | none | 0 | 18.65 | 74.0% |
| S1 | main dish +1, 12:00 to 13:00 | 60 | 8.11 | 59.6% |
| S2 | S1 and soup +1, 12:00 to 12:30 | 90 | 5.91 | 48.3% |
| S3 | S1 and a second helper at soup 12:00 to 12:30, then at payment 12:30 to 13:00 | 120 | 3.43 | 31.0% |
| S4 (recommended) | S1 and soup +1 and payment +1, 12:00 to 12:30 | 120 | 1.52 | 4.8% |
| S5 | all three stations +1, 12:00 to 13:00 | 180 | 1.24 | 2.7% |

On 500-customer days S4 misses the 10% target; starting the main dish helper at 11:30 (150 staff-minutes) meets it. S4 entered in **Admin → Shifts** is three rows: main dish 12:00 to 13:00, soup and rice 12:00 to 12:30, and payment 12:00 to 12:30, each with 2 staff.

## Accuracy and range

On 300 held-out simulated days the gradient boosting model has a mean absolute error of 0.50 minutes and R² 0.993 per customer, against 0.58 for the fluid estimate alone. These figures describe agreement with the simulation, not field accuracy; no real waiting time has been used yet.

The simulation covered daily volumes of 400 to 500, two staff at most per station, and extra staff only between 12:00 and 13:00. The API reports a range note when entries in the last 15 or 30 minutes, entries since 11:30, or the fluid estimate are above the 99th percentile simulated for that half-hour, or when a staffing level was never simulated then. The estimate is still returned and shown with the note. Group arrivals, people who enter without queueing, other menus, breaks, and three or more staff at a station were never simulated.

## Pace calibration

QueueBrew adds one step the hand-off does not have. Before the model runs, the mean service times are divided by today's pace factor, fitted to the Payment done presses (`services/backend/pace.py`). The pay ratio that separates a slow line from missed presses and non-queuers comes from earlier service days. The method, its limits, and its simulated results are in the README under "Pace calibration from Payment done presses". The trained model file is unchanged; only its service-time input moves with the observed pace.

## Checking it against the register

**Admin → Model** compares each estimate, with and without pace, with a measured wait. Register payments are matched first in, first out to the door entries of the same day, skipping entries that are still unpaid once the register has been idle for 3 minutes, and the measured queueing time is the time from entry to payment minus the profile's total mean service time (0.80 minutes by default). The check reports the mean absolute error and the bias (estimate minus measured) overall and per half-hour for the last `HISTORY_DAYS` days. Missed or double door counts, payments not pressed, and people who do not queue distort this matching; it is a running check, not a substitute for stopwatch pairs.

## Field validation plan

1. On at least 10 service days, keep the door counter running and enter the actual shift plan, including late arrivals and early departures.
2. On some of those days, record door entry and payment exit times with a stopwatch for 20 to 30 customers. Note whether anyone enters without joining the line.
3. For each stopwatch customer, compare the estimate at their entry time with the measured time minus about 0.8 minutes of service. Report the mean absolute error and the bias per half-hour.
4. If the bias is systematic, first recalibrate the inputs: the share of entrants who queue and the mean service times in the profile. Then the Industrial Engineering team reruns the simulation and retrains; replace `wait_model.joblib` with the new file and repeat the check.
5. Once enough real pairs exist, train or fine-tune on real data split by day.

Keep real measurements apart from simulated data, with their date and source.
