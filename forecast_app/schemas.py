# File: forecast_app/schemas.py
from datetime import datetime
from typing import Any
from pydantic import AliasChoices, BaseModel, Field


class ObservationInput(BaseModel):
    station: str = Field(..., min_length=1, description="Tên trạm quan trắc")
    source_datetime: datetime = Field(..., description="Thời điểm quan trắc (ISO 8601)")
    pm25: float | None = Field(default=None, ge=0.0)
    pm10: float | None = Field(default=None, ge=0.0)
    so2: float | None = Field(default=None, ge=0.0)
    no2: float | None = Field(default=None, ge=0.0)
    co: float | None = Field(default=None, ge=0.0)
    o3: float | None = Field(default=None, ge=0.0)
    temperature: float | None = Field(default=None, validation_alias=AliasChoices("temperature", "temp"))
    pressure: float | None = Field(default=None, validation_alias=AliasChoices("pressure", "pres"))
    dew_point: float | None = Field(default=None, validation_alias=AliasChoices("dew_point", "dewp"))
    rain: float | None = Field(default=None, ge=0.0)
    wind_speed: float | None = Field(default=None, ge=0.0, validation_alias=AliasChoices("wind_speed", "wspm"))
    wd: str | None = None


class ForecastResponse(BaseModel):
    station: str
    observation_time: datetime
    forecast_for_time: datetime
    current_pm25: float | None
    predicted_pm25_t1: float
    aqi_category: str
    model_name: str
    history_points: int
    used_features_count: int


class ScenarioRequest(BaseModel):
    station: str = Field(..., min_length=1)
    values: dict[str, Any]


class OutlookPoint(BaseModel):
    horizon_hours: int
    forecast_time: datetime
    predicted_pm25: float
    aqi_category: str


class ForecastRecord(BaseModel):
    station: str
    observation_time: datetime
    forecast_time: datetime
    observed_pm25: float | None
    predicted_pm25: float
    aqi_category: str
    horizon_hours: int = 1
    model_version: str
    source_session_id: str | None = None
    source_sequence: int | None = None
    # Dự báo xa hơn (3 giờ, 6 giờ). Rỗng nếu chưa có mô hình phụ.
    outlook: list[OutlookPoint] = Field(default_factory=list)


class ForecastsLatestResponse(BaseModel):
    generated_at: datetime
    status: str  # "ready" | "warming_up" | "no_data"
    count: int
    warming_up_stations: dict[str, str] = Field(default_factory=dict)
    forecasts: list[ForecastRecord]


class HealthResponse(BaseModel):
    status: str
    data_status: str  # "ready" | "warming_up" | "no_data" | "disconnected"
    model_loaded: bool
    model_name: str | None = None
    consumer_connected: bool
    source_session_id: str | None = None
    last_sequence: int | None = None
    tracked_stations: int
    total_buffered_observations: int
    buffer_ready_stations: int
    latest_forecast_at: datetime | None = None
    last_poll_at: datetime | None = None
    last_error: str | None = None
    metrics_summary: dict[str, Any] | None = None