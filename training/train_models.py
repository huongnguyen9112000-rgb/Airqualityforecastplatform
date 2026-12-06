# File: training/train_models.py
import json
import time
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor, StackingRegressor, VotingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

DATA_FILE = Path("data/training_features.parquet")
ARTIFACTS_DIR = Path("artifacts")
TARGET_COL = "pm25_target"
DROP_COLS = {"source_datetime", "station", "wd", TARGET_COL}


def eval_metrics(y_true: pd.Series, y_pred: np.ndarray) -> dict[str, float]:
    y_true_arr = np.asarray(y_true, dtype=float)
    y_pred_arr = np.asarray(y_pred, dtype=float)
    mae = float(mean_absolute_error(y_true_arr, y_pred_arr))
    rmse = float(np.sqrt(mean_squared_error(y_true_arr, y_pred_arr)))
    r2 = float(r2_score(y_true_arr, y_pred_arr))
    return {"mae": round(mae, 4), "rmse": round(rmse, 4), "r2": round(r2, 4)}


def main() -> None:
    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Không tìm thấy {DATA_FILE}. Hãy chạy training/prepare_training_data.py trước."
        )

    df = pd.read_parquet(DATA_FILE)
    df["source_datetime"] = pd.to_datetime(df["source_datetime"])
    df = df.sort_values(["source_datetime", "station"]).dropna(subset=[TARGET_COL]).reset_index(drop=True)

    feature_cols = [
        c for c in df.columns
        if c not in DROP_COLS and pd.api.types.is_numeric_dtype(df[c])
    ]
    if not feature_cols:
        raise ValueError("Không tìm thấy cột đặc trưng số hợp lệ để huấn luyện.")

    # float32 dùng ít RAM hơn một nửa so với float64, độ chính xác vẫn đủ cho cây quyết định
    df[feature_cols] = df[feature_cols].astype("float32")  

   

    # Chia theo mốc thời gian (70% train, 15% valid, 15% test) để tránh rò rỉ tương lai
    unique_times = np.sort(df["source_datetime"].unique())
    n_times = len(unique_times)
    t_train_end = unique_times[int(n_times * 0.70)]
    t_val_end = unique_times[int(n_times * 0.85)]

    train_df = df[df["source_datetime"] <= t_train_end]
    val_df = df[(df["source_datetime"] > t_train_end) & (df["source_datetime"] <= t_val_end)]
    test_df = df[df["source_datetime"] > t_val_end]

    X_train, y_train = train_df[feature_cols], train_df[TARGET_COL]
    X_val, y_val = val_df[feature_cols], val_df[TARGET_COL]
    X_test, y_test = test_df[feature_cols], test_df[TARGET_COL]

    # Dùng n_jobs=1 để tránh lỗi BrokenProcessPool trên Windows
    rf_model = Pipeline([
        ("imputer", SimpleImputer(strategy="mean")),
        ("rf", RandomForestRegressor(
            n_estimators=80,
            max_depth=16,
            min_samples_leaf=5,
            n_jobs=-1,
            random_state=42,
        )),
    ])

    ridge_model = Pipeline([
        ("imputer", SimpleImputer(strategy="mean")),
        ("scaler", StandardScaler()),
        ("ridge", Ridge(alpha=10.0)),
    ])

    rf_alt_model = Pipeline([
        ("imputer", SimpleImputer(strategy="mean")),
        ("rf_alt", RandomForestRegressor(
            n_estimators=60,
            max_depth=12,
            min_samples_leaf=10,
            n_jobs=-1,
            random_state=101,
        )),
    ])

    voting_model = VotingRegressor(
        estimators=[
            ("rf", rf_model),
            ("ridge", ridge_model),
            ("rf_alt", rf_alt_model),
        ],
        n_jobs=1,
    )

    stacking_model = StackingRegressor(
        estimators=[
            ("rf", rf_model),
            ("ridge", ridge_model),
        ],
        final_estimator=Ridge(alpha=1.0),
        cv=3,
        n_jobs=1,
    )

    candidates = {
        "random_forest": rf_model,
        "voting_ensemble": voting_model,
        "stacking_ensemble": stacking_model,
    }

    valid_summary: dict[str, dict[str, float]] = {}
    best_name = ""
    best_rmse = float("inf")
    best_estimator = None

    for name, model in candidates.items():
        print(f"[TRAIN] Đang huấn luyện {name}...")
        model.fit(X_train, y_train)
        val_pred = model.predict(X_val)
        metrics = eval_metrics(y_val, val_pred)
        valid_summary[name] = metrics
        print(f"[VALID] {name}: {metrics}")
        if metrics["rmse"] < best_rmse:
            best_rmse = metrics["rmse"]
            best_name = name
            best_estimator = model

    assert best_estimator is not None
    # Huấn luyện lại mô hình tốt nhất trên train + val trước khi đánh giá test
    train_val_df = pd.concat([train_df, val_df], ignore_index=True)
    print(f"[REFIT] {best_name}, {len(train_val_df)} dòng, {len(feature_cols)} cột...", flush=True)
    start = time.time()
    best_estimator.fit(train_val_df[feature_cols], train_val_df[TARGET_COL])
    print(f"[REFIT] Xong sau {(time.time() - start) / 60:.1f} phút", flush=True)
    test_pred = best_estimator.predict(X_test)
    test_metrics = eval_metrics(y_test, test_pred)

    # Baseline persistence (dự đoán bằng pm25 hiện tại nếu có, ngược lại dùng lag 1)
    if "pm25" in test_df.columns:
        base_pred = test_df["pm25"].fillna(test_df.get("pm25_lag_1", 0.0))
    else:
        base_pred = test_df["pm25_lag_1"]
    baseline_metrics = eval_metrics(y_test, base_pred)

    per_station: dict[str, dict[str, float]] = {}
    test_eval = test_df.copy()
    test_eval["pred"] = test_pred
    for station, grp in test_eval.groupby("station"):
        per_station[str(station)] = eval_metrics(grp[TARGET_COL], grp["pred"])

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(best_estimator, ARTIFACTS_DIR / "model.joblib")
    (ARTIFACTS_DIR / "feature_columns.json").write_text(
        json.dumps(feature_cols, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    metrics_payload = {
        "best_model": best_name,
        "num_features": len(feature_cols),
        "train_rows": int(len(train_df)),
        "val_rows": int(len(val_df)),
        "test_rows": int(len(test_df)),
        "test_range": [str(test_df["source_datetime"].min()), str(test_df["source_datetime"].max())],
        "validation_by_model": valid_summary,
        "test_overall": test_metrics,
        "test_baseline_lag1": baseline_metrics,
        "test_by_station": per_station,
    }
    (ARTIFACTS_DIR / "metrics.json").write_text(
        json.dumps(metrics_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"[DONE] Best model: {best_name}")
    print(f"[TEST] {best_name}: {test_metrics} | baseline: {baseline_metrics}")


if __name__ == "__main__":
    main()