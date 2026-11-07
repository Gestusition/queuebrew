# Cafeteria waiting-time prediction model

Hand-off from the Industrial Engineering part of the project
"Smart Cafeteria Queue Monitoring and Waiting Time Optimization System".

## Files
| File | Purpose |
|---|---|
| `training_data.csv` | 6,000 rows: one row = one half-hour interval of one simulated day |
| `train_model.py` | Trains linear regression and gradient boosting, prints test accuracy, saves the model |
| `wait_model.joblib` | Trained gradient boosting model (created by `train_model.py`) |
| `predict.py` | `predict_wait(...)` function to call from the web application |

## Quick start
```
pip install pandas scikit-learn joblib
python train_model.py      # creates wait_model.joblib
python predict.py          # example predictions
```
In the web app:
```python
from predict import predict_wait
minutes = predict_wait(clock="12:15", people_in_system=42)   # people = entrance - exit sensor count
```

## Model inputs
| Feature | Meaning | Source in the live system |
|---|---|---|
| `people_in_system` | People inside the serving line at that moment | Sensors: entrance count - exit count |
| `interval_no` | Half-hour interval of the day (1 = 11:30-12:00 ... 6 = 14:00-15:00) | Clock |
| `arrival_rate` | Expected arrivals per hour in that interval | Calculated from `daily_customers` |
| `daily_customers` | Expected customers that day | Weekday (Mon-Wed 500, Thu 450, Fri 400) |
| `wet_share` | Share of customers taking a wet main dish | Daily menu (default 0.4) |
| `soup_servers`, `main_servers`, `payment_servers` | Staff at each station | Shift plan (normally 1; recommended plan: 2 at soup-rice and main dish 11:30-12:30) |

Output: expected total waiting time in the three queues, in minutes.

## Accuracy (test days not used in training)
| Model | MAE | RMSE | R2 |
|---|---|---|---|
| Linear regression | 1.93 min | 2.86 min | 0.778 |
| Gradient boosting | 0.69 min | 1.47 min | 0.941 |

The most important input is `people_in_system`, i.e. the live sensor count.

## Where the data come from
The training data were generated with a discrete-event simulation that replicates the
Arena model of the cafeteria (three serial stations, time-dependent arrivals, mean service
times from direct observation). When real sensor data are collected, append them to
`training_data.csv` in the same columns and re-run `train_model.py`.
