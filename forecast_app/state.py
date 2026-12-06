# File: forecast_app/state.py
"""Lưu các dự báo đã phát ra và đối chiếu với quan trắc thật khi giờ đó về.

Mỗi dự báo cho thời điểm T được ghi lại. Khi quan trắc của giờ T xuất hiện trong buffer,
sai số = thực tế - dự báo. Đồng thời so với baseline "giữ nguyên PM2.5 hiện tại".
"""
from collections import defaultdict, deque
import math
import threading
from typing import Any

import pandas as pd


class ForecastTracker:
    def __init__(self, max_errors_per_station: int = 200, max_pending_per_station: int = 200) -> None:
        self._lock = threading.Lock()
        self._max_errors = max_errors_per_station
        self._max_pending = max_pending_per_station
        self._pending: dict[str, dict[pd.Timestamp, dict[str, Any]]] = defaultdict(dict)
        self._errors: dict[str, deque[dict[str, Any]]] = defaultdict(
            lambda: deque(maxlen=self._max_errors)
        )
        self._last_evaluated: dict[str, pd.Timestamp] = {}
        self._key: Any = None

    # ---------- quản lý vòng đời ----------
    def reset(self) -> None:
        with self._lock:
            self._pending.clear()
            self._errors.clear()
            self._last_evaluated.clear()

    def sync_key(self, key: Any) -> None:
        """Gọi mỗi vòng với (session_id, cycle). Khi key đổi thì xoá hết (thời gian nhảy ngược)."""
        if key != self._key:
            self._key = key
            self.reset()

    # ---------- ghi dự báo ----------
    def record(self, station: str, forecast_time: Any, predicted: float, observed_at_issue: float | None) -> bool:
        ts = pd.Timestamp(forecast_time)
        with self._lock:
            last = self._last_evaluated.get(station)
            if last is not None and ts <= last:
                return False
            pend = self._pending[station]
            if ts in pend:
                return False
            pend[ts] = {
                "predicted": float(predicted),
                "observed_at_issue": None if observed_at_issue is None else float(observed_at_issue),
            }
            while len(pend) > self._max_pending:
                pend.pop(min(pend))
            return True

    # ---------- đối chiếu ----------
    def evaluate(self, buffer: Any) -> int:
        """Duyệt các dự báo đang chờ; nếu đã có quan trắc thật thì tính sai số. Trả về số mẫu mới."""
        with self._lock:
            stations = [s for s, p in self._pending.items() if p]
        done = 0
        for station in stations:
            df = buffer.get_station_dataframe(station)
            if df.empty or "pm25" not in df.columns:
                continue
            series = df.set_index("source_datetime")["pm25"]
            latest = df["source_datetime"].iloc[-1]
            with self._lock:
                pend = self._pending[station]
                for ts in sorted(pend):
                    item = pend[ts]
                    if ts in series.index:
                        actual = series.loc[ts]
                        if pd.notna(actual):
                            actual = float(actual)
                            base = item["observed_at_issue"]
                            self._errors[station].append(
                                {
                                    "station": station,
                                    "forecast_time": ts.isoformat(),
                                    "predicted": round(item["predicted"], 2),
                                    "actual": round(actual, 2),
                                    "error": round(actual - item["predicted"], 2),
                                    "abs_error": round(abs(actual - item["predicted"]), 2),
                                    "baseline_abs_error": None if base is None else round(abs(actual - base), 2),
                                }
                            )
                            self._last_evaluated[station] = ts
                            done += 1
                        del pend[ts]
                    elif latest >= ts + pd.Timedelta(hours=3):
                        del pend[ts]  # giờ này không bao giờ về (mất dữ liệu): bỏ
        return done

    # ---------- báo cáo ----------
    @staticmethod
    def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        if n == 0:
            return {"n": 0, "mae": None, "rmse": None, "bias": None, "baseline_mae": None}
        errs = [r["error"] for r in rows]
        base = [r["baseline_abs_error"] for r in rows if r["baseline_abs_error"] is not None]
        return {
            "n": n,
            "mae": round(sum(r["abs_error"] for r in rows) / n, 3),
            "rmse": round(math.sqrt(sum(e * e for e in errs) / n), 3),
            "bias": round(sum(errs) / n, 3),  # thực tế - dự báo: > 0 nghĩa là dự báo thấp hơn thực tế
            "baseline_mae": round(sum(base) / len(base), 3) if base else None,
        }

    def summary(self) -> dict[str, Any]:
        with self._lock:
            per = {s: list(d) for s, d in self._errors.items() if d}
            pending = sum(len(p) for p in self._pending.values())
        all_rows = [r for rows in per.values() for r in rows]
        return {
            "overall": self._agg(all_rows),
            "by_station": {s: self._agg(rows) for s, rows in sorted(per.items())},
            "pending": pending,
        }

    def recent(self, station: str | None = None, limit: int = 48) -> list[dict[str, Any]]:
        with self._lock:
            if station:
                rows = list(self._errors.get(station, []))
            else:
                rows = [r for d in self._errors.values() for r in d]
        rows.sort(key=lambda r: r["forecast_time"])
        return rows[-max(1, min(limit, 500)):]