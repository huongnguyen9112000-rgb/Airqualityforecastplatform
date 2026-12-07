# File: training/train_horizons.py
"""Huấn luyện thêm mô hình dự báo 3 giờ và 6 giờ (mô hình 1 giờ giữ nguyên).

Mỗi mốc là một mô hình riêng (HistGradientBoosting, nhẹ và nhanh), dùng đúng 62 đặc trưng
trong artifacts/feature_columns.json nên không cần đổi phần tạo đặc trưng lúc chạy thật.

Chạy:  python -m training.train_horizons
Kết quả: artifacts/model_h3.joblib, artifacts/model_h6.joblib, artifacts/metrics_horizons.json
"""
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

DATA_FILE = Path("data/training_features.parquet")
ARTIFACTS_DIR = Path("artifacts")
HORIZONS = (3, 6)


def eval_metrics(y_true, y_pred) -> dict[str, float]:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return {
        "mae": round(float(mean_absolute_error(y_true, y_pred)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y_true, y_pred))), 4),
        "r2": round(float(r2_score(y_true, y_pred)), 4),
    }


def add_horizon_target(df: pd.DataFrame, hours: int) -> pd.DataFrame:
    """Thêm cột target_h{hours} = PM2.5 thật tại t + hours.

    pm25_target ở dòng t là PM2.5 tại t + 1, nên PM2.5 tại t + hours chính là
    pm25_target của dòng (t + hours - 1). Ghép theo (trạm, thời điểm) để không bị lệch khi có khoảng trống.
    """
    key = df[["station", "source_datetime", "pm25_target"]].dropna(subset=["pm25_target"]).copy()
    key["source_datetime"] = key["source_datetime"] - pd.Timedelta(hours=hours - 1)
    key = key.rename(columns={"pm25_target": f"target_h{hours}"})
    return df.merge(key, on=["station", "source_datetime"], how="left")


def split_by_time(df: pd.DataFrame):
    """Cùng cách chia 70/15/15 theo thời gian như train_models.py."""
    times = np.sort(df["source_datetime"].unique())
    t_train_end = times[int(len(times) * 0.70)]
    t_val_end = times[int(len(times) * 0.85)]
    train = df[df["source_datetime"] <= t_train_end]
    val = df[(df["source_datetime"] > t_train_end) & (df["source_datetime"] <= t_val_end)]
    test = df[df["source_datetime"] > t_val_end]
    return train, val, test


def make_model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(
        loss="absolute_error",  # tối ưu trực tiếp MAE, ít bị ảnh hưởng bởi các đỉnh ô nhiễm cực lớn
        learning_rate=0.06,
        max_iter=300,
        max_depth=8,
        min_samples_leaf=40,
        l2_regularization=1.0,
        random_state=42,
    )


def main() -> None:
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"Không tìm thấy {DATA_FILE}. Hãy chạy training/prepare_training_data.py trước.")
    features = json.loads((ARTIFACTS_DIR / "feature_columns.json").read_text(encoding="utf-8"))

    df = pd.read_parquet(DATA_FILE)
    df["source_datetime"] = pd.to_datetime(df["source_datetime"])
    df = df.sort_values(["source_datetime", "station"]).reset_index(drop=True)
    df[features] = df[features].astype("float32")

    report: dict = {"features": len(features), "horizons": {}}
    for h in HORIZONS:
        start = time.time()
        col = f"target_h{h}"
        data = add_horizon_target(df, h).dropna(subset=[col, "pm25"])
        train, val, test = split_by_time(data)
        print(f"[h={h}] train {len(train):,} | val {len(val):,} | test {len(test):,}", flush=True)

        model = make_model().fit(train[features], train[col])
        val_metrics = eval_metrics(val[col], model.predict(val[features]))

        # Huấn luyện lại trên train + val rồi chấm trên test (test chưa từng được nhìn thấy)
        trainval = pd.concat([train, val])
        final = make_model().fit(trainval[features], trainval[col])
        pred = final.predict(test[features])
        test_metrics = eval_metrics(test[col], pred)
        baseline = eval_metrics(test[col], test["pm25"])  # giữ nguyên PM2.5 hiện tại
        gain = round(100 * (baseline["mae"] - test_metrics["mae"]) / baseline["mae"], 2)

        out = ARTIFACTS_DIR / f"model_h{h}.joblib"
        joblib.dump(final, out, compress=3)
        report["horizons"][str(h)] = {
            "model": "HistGradientBoostingRegressor",
            "validation": val_metrics,
            "test": test_metrics,
            "test_baseline_persistence": baseline,
            "mae_improvement_pct": gain,
            "train_rows": int(len(trainval)),
            "test_rows": int(len(test)),
            "file": out.name,
        }
        print(
            f"[h={h}] TEST MAE {test_metrics['mae']} | baseline {baseline['mae']} | "
            f"giảm {gain}% | file {out.stat().st_size / 1e6:.1f} MB | {(time.time() - start) / 60:.1f} phút",
            flush=True,
        )

    (ARTIFACTS_DIR / "metrics_horizons.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("Đã ghi artifacts/metrics_horizons.json")


if __name__ == "__main__":
    main()
