# File: forecast_app/buffer.py
from collections import defaultdict, deque
from datetime import datetime
import threading
from typing import Any
import pandas as pd


class StationObservationBuffer:
    def __init__(self, max_len_per_station: int = 72) -> None:
        self.max_len_per_station = max_len_per_station
        self._lock = threading.Lock()
        # Lưu dict theo station -> sorted list of dict records theo source_datetime
        self._records: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def add_observation(self, obs: dict[str, Any]) -> None:
        station = str(obs["station"]).strip()
        ts = pd.to_datetime(obs["source_datetime"])
        if pd.isna(ts):
            return

        record = dict(obs)
        record["station"] = station
        record["source_datetime"] = ts.to_pydatetime()

        with self._lock:
            items = self._records[station]
            # Nếu cùng mốc thời gian thì cập nhật đè; ngược lại chèn đúng thứ tự thời gian
            replaced = False
            for idx, existing in enumerate(items):
                if existing["source_datetime"] == record["source_datetime"]:
                    items[idx] = record
                    replaced = True
                    break
            if not replaced:
                items.append(record)
                items.sort(key=lambda r: r["source_datetime"])

            if len(items) > self.max_len_per_station:
                self._records[station] = items[-self.max_len_per_station :]

    def add_many(self, observations: list[dict[str, Any]]) -> int:
        for item in observations:
            self.add_observation(item)
        return len(observations)

    def get_station_dataframe(self, station: str) -> pd.DataFrame:
        station_key = station.strip()
        with self._lock:
            rows = list(self._records.get(station_key, []))
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        df["source_datetime"] = pd.to_datetime(df["source_datetime"])
        return df.sort_values("source_datetime").reset_index(drop=True)

    def list_stations(self) -> list[str]:
        with self._lock:
            return sorted(self._records.keys())

    def clear(self) -> None:
        """Xoá toàn bộ buffer (khi session hoặc cycle của simulator đổi)."""
        with self._lock:
            self._records.clear()

    def count(self, station: str) -> int:
        with self._lock:
            return len(self._records.get(station.strip(), []))

    def stats(self, min_history: int = 25) -> dict[str, int]:
        with self._lock:
            stations = len(self._records)
            total_obs = sum(len(v) for v in self._records.values())
            ready = sum(1 for v in self._records.values() if len(v) >= min_history)
        return {
            "tracked_stations": stations,
            "total_buffered_observations": total_obs,
            "buffer_ready_stations": ready,
        }
    @staticmethod
    def latest_timestamp(df: pd.DataFrame) -> datetime:
        return pd.to_datetime(df["source_datetime"].iloc[-1]).to_pydatetime()