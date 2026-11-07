"""Predict the expected waiting time for a customer arriving now.

Import predict_wait() in the web application, or run this file for an example.
"""
import joblib
import pandas as pd

_bundle = joblib.load("wait_model.joblib")
_model, _features = _bundle["model"], _bundle["features"]

# Half-hour intervals of the service day (11:30-15:00)
INTERVALS = [("11:30", "12:00"), ("12:00", "12:30"), ("12:30", "13:00"),
             ("13:00", "13:30"), ("13:30", "14:00"), ("14:00", "15:00")]
# Share of daily customers in each interval (cafeteria manager's pattern)
SHAPE = [100, 200, 100, 60, 30, 10]
DURATION_MIN = [30, 30, 30, 30, 30, 60]


def interval_no(hhmm: str) -> int:
    """Return 1..6 for a clock time such as '12:10'."""
    h, m = map(int, hhmm.split(":"))
    t = h * 60 + m
    for i, (a, b) in enumerate(INTERVALS, 1):
        ah, am = map(int, a.split(":")); bh, bm = map(int, b.split(":"))
        if ah * 60 + am <= t < bh * 60 + bm:
            return i
    raise ValueError("Cafeteria is open 11:30-15:00")


def predict_wait(clock: str, people_in_system: int, daily_customers: int = 470,
                 wet_share: float = 0.4, soup_servers: int = 1, main_servers: int = 1,
                 payment_servers: int = 1) -> float:
    """Expected total waiting time (minutes) for a customer arriving at `clock`.

    people_in_system = entrance count - exit count from the sensors.
    daily_customers  = expected customers today (Mon-Wed 500, Thu 450, Fri 400).
    wet_share        = share of customers taking a wet main dish (menu).
    """
    k = interval_no(clock)
    arrival_rate = daily_customers * SHAPE[k - 1] / 500 / DURATION_MIN[k - 1] * 60
    row = pd.DataFrame([{
        "daily_customers": daily_customers, "wet_share": wet_share, "interval_no": k,
        "arrival_rate": arrival_rate, "soup_servers": soup_servers, "main_servers": main_servers,
        "payment_servers": payment_servers, "people_in_system": people_in_system}])[_features]
    return max(0.0, float(_model.predict(row)[0]))


if __name__ == "__main__":
    for clock, people in [("11:45", 10), ("12:15", 60), ("12:15", 15), ("13:40", 3)]:
        print(f"{clock}, {people:3d} people in system -> about {predict_wait(clock, people):.1f} min wait")
