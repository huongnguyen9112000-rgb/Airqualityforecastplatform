# File: training/build_observations_parquet.py
from pathlib import Path
import pandas as pd

RAW_DIR = Path("data/raw_csv")  # Thư mục chứa 12 file PRSA_Data_2017_*
OUT_FILE = Path("data/observations.parquet")


def main() -> None:
    frames = []
    for csv_path in sorted(RAW_DIR.glob("*.csv")):
        df = pd.read_csv(csv_path)
        source_datetime = pd.to_datetime(
            dict(year=df["year"], month=df["month"], day=df["day"], hour=df["hour"])
        )
        mapped = pd.DataFrame({
            "station": df["station"].astype(str).str.strip(),
            "source_datetime": source_datetime,
            "pm25": pd.to_numeric(df["PM2.5"], errors="coerce"),
            "pm10": pd.to_numeric(df["PM10"], errors="coerce"),
            "so2": pd.to_numeric(df["SO2"], errors="coerce"),
            "no2": pd.to_numeric(df["NO2"], errors="coerce"),
            "co": pd.to_numeric(df["CO"], errors="coerce"),
            "o3": pd.to_numeric(df["O3"], errors="coerce"),
            "temperature": pd.to_numeric(df["TEMP"], errors="coerce"),
            "pressure": pd.to_numeric(df["PRES"], errors="coerce"),
            "dew_point": pd.to_numeric(df["DEWP"], errors="coerce"),
            "rain": pd.to_numeric(df["RAIN"], errors="coerce"),
            "wind_speed": pd.to_numeric(df["WSPM"], errors="coerce"),
        })
        frames.append(mapped)

    full = pd.concat(frames, ignore_index=True)
    full = full.sort_values(["station", "source_datetime"]).reset_index(drop=True)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    full.to_parquet(OUT_FILE, index=False)
    print(f"Wrote {len(full):,} rows across {full['station'].nunique()} stations to {OUT_FILE}")


if __name__ == "__main__":
    main()