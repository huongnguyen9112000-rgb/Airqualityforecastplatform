# File: training/evaluate.py
"""Đánh giá lại model đã lưu trên tập test (cùng cách chia thời gian như train_models.py).

Chạy:  python -m training.evaluate
In ra MAE / RMSE / R2 của baseline (PM2.5 hiện tại) và model, theo từng trạm,
và ghi kết quả vào artifacts/evaluation.json.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

DATA_FILE = Path("data/training_features.parquet")
ARTIFACTS_DIR = Path("artifacts")
TARGET_COL = "pm25_target"


def metrics(y_true, y_pred) -> dict:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return {
        "mae": round(float(mean_absolute_error(y_true, y_pred)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y_true, y_pred))), 4),
        "r2": round(float(r2_score(y_true, y_pred)), 4),
    }


def load_test_set() -> pd.DataFrame:
    df = pd.read_parquet(DATA_FILE)
    df["source_datetime"] = pd.to_datetime(df["source_datetime"])
    df = df.sort_values(["source_datetime", "station"]).dropna(subset=[TARGET_COL]).reset_index(drop=True)
    times = np.sort(df["source_datetime"].unique())
    t_val_end = times[int(len(times) * 0.85)]  # giống train_models.py: 70/15/15 theo thời gian
    return df[df["source_datetime"] > t_val_end].copy()


def main() -> None:
    model = joblib.load(ARTIFACTS_DIR / "model.joblib")
    features = json.loads((ARTIFACTS_DIR / "feature_columns.json").read_text(encoding="utf-8"))
    test = load_test_set()
    test = test.dropna(subset=["pm25"])  # baseline cần PM2.5 hiện tại

    y = test[TARGET_COL]
    pred = model.predict(test[features].astype("float32"))
    baseline = test["pm25"]  # giữ nguyên PM2.5 hiện tại

    result = {
        "test_rows": int(len(test)),
        "test_range": [str(test["source_datetime"].min()), str(test["source_datetime"].max())],
        "model": metrics(y, pred),
        "baseline_lag1": metrics(y, baseline),
        "by_station": {},
    }
    result["mae_improvement_pct"] = round(
        100 * (result["baseline_lag1"]["mae"] - result["model"]["mae"]) / result["baseline_lag1"]["mae"], 2
    )
    for name, part in test.assign(_pred=pred).groupby("station"):
        result["by_station"][name] = {
            "model": metrics(part[TARGET_COL], part["_pred"]),
            "baseline_lag1": metrics(part[TARGET_COL], part["pm25"]),
        }

    out = ARTIFACTS_DIR / "evaluation.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Test: {result['test_rows']:,} dòng, {result['test_range'][0]} -> {result['test_range'][1]}")
    print(f"{'':16}{'MAE':>8}{'RMSE':>8}{'R2':>8}")
    print(f"{'Baseline lag1':16}{result['baseline_lag1']['mae']:8.3f}{result['baseline_lag1']['rmse']:8.3f}{result['baseline_lag1']['r2']:8.4f}")
    print(f"{'Model':16}{result['model']['mae']:8.3f}{result['model']['rmse']:8.3f}{result['model']['r2']:8.4f}")
    print(f"MAE giảm {result['mae_improvement_pct']}% so với baseline")
    print("\nTheo trạm (MAE model / baseline):")
    for name, v in result["by_station"].items():
        print(f"  {name:16}{v['model']['mae']:8.3f} / {v['baseline_lag1']['mae']:.3f}")
    print(f"\nĐã ghi {out}")


if __name__ == "__main__":
    main()
