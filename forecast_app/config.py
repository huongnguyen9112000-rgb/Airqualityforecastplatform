# File: forecast_app/config.py
from dataclasses import dataclass, field
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ARTIFACTS_DIR = Path(os.getenv("ARTIFACTS_DIR", str(ROOT_DIR / "artifacts")))


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Realtime Air Quality Forecast Platform")
    app_version: str = os.getenv("APP_VERSION", "1.0.0")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))

    # Chỉ cần gốc của simulator, KHÔNG kèm /api/v1 (consumer tự thêm).
    observation_http_url: str = os.getenv(
        "OBSERVATION_HTTP_URL",
        "https://beijing-observation-simulator.onrender.com",
    ).rstrip("/")
    observation_api_prefix: str = os.getenv("OBSERVATION_API_PREFIX", "/api/v1")

    poll_interval_seconds: float = float(os.getenv("POLL_INTERVAL_SECONDS", "3.0"))
        # Vòng nền chấm sai số dự báo: càng thưa càng nhẹ máy (mỗi lần chạy dự báo cả 12 trạm).
    tracker_interval_seconds: float = float(os.getenv("TRACKER_INTERVAL_SECONDS", "10.0"))
    # Render free tier ngủ khi không có request; lần gọi đầu có thể mất 30-60 giây.
    request_timeout_seconds: float = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "60.0"))
    # Số sự kiện (mỗi sự kiện = 1 giờ) lấy lại khi khởi động hoặc khi đổi session.
    backfill_events: int = int(os.getenv("BACKFILL_EVENTS", "72"))
    max_history_per_station: int = int(os.getenv("MAX_HISTORY_PER_STATION", "72"))
    # Cần tối thiểu bấy nhiêu giờ dữ liệu của trạm thì mới dự báo (lag lớn nhất = 24).
    min_history_hours: int = int(os.getenv("MIN_HISTORY_HOURS", "25"))
    model_version: str = os.getenv("MODEL_VERSION", "rf-ensemble-v1")

    artifacts_dir: Path = field(default_factory=lambda: DEFAULT_ARTIFACTS_DIR)
    model_path: Path = field(
        default_factory=lambda: Path(os.getenv("MODEL_PATH", str(DEFAULT_ARTIFACTS_DIR / "model.joblib")))
    )
    feature_columns_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("FEATURE_COLUMNS_PATH", str(DEFAULT_ARTIFACTS_DIR / "feature_columns.json"))
        )
    )
    metrics_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("METRICS_PATH", str(DEFAULT_ARTIFACTS_DIR / "metrics.json"))
        )
    )


settings = Settings()