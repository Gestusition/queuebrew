"""Train the waiting-time prediction model (gradient boosting) and save it.

Usage:  python train_model.py
Needs:  pip install pandas scikit-learn joblib
Output: wait_model.joblib  +  test metrics printed to the console
"""
import joblib
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

FEATURES = ["daily_customers", "wet_share", "interval_no", "arrival_rate",
            "soup_servers", "main_servers", "payment_servers", "people_in_system"]
TARGET = "avg_wait_min"

df = pd.read_csv("training_data.csv")
train, test = df[df.replication < 30], df[df.replication >= 30]   # split by simulated day

models = {
    "Linear regression": LinearRegression(),
    "Gradient boosting": GradientBoostingRegressor(n_estimators=300, max_depth=3,
                                                   learning_rate=0.05, random_state=0),
}
for name, m in models.items():
    m.fit(train[FEATURES], train[TARGET])
    p = m.predict(test[FEATURES])
    print(f"{name:18s}  MAE={mean_absolute_error(test[TARGET], p):.2f} min  "
          f"RMSE={mean_squared_error(test[TARGET], p) ** 0.5:.2f} min  R2={r2_score(test[TARGET], p):.3f}")

joblib.dump({"model": models["Gradient boosting"], "features": FEATURES}, "wait_model.joblib")
print("Saved wait_model.joblib")
