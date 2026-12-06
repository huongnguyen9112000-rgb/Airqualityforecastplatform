# Dự báo PM2.5 realtime cho 12 trạm quan trắc Bắc Kinh

Dự án 3: nền tảng dự báo PM2.5 của **giờ kế tiếp** cho 12 trạm, dùng dữ liệu realtime từ dịch vụ giả lập quan trắc. Một dịch vụ web duy nhất (FastAPI) vừa cung cấp Forecast API vừa phục vụ dashboard.

- Demo: https://airqualityforecastplatform.onrender.com
- Dịch vụ giả lập dữ liệu: https://beijing-observation-simulator.onrender.com/api/v1/live
- Dữ liệu huấn luyện: UCI Beijing Multi-Site Air Quality (12 trạm, 2013–2017)

> Dịch vụ chạy trên gói miễn phí của Render nên có thể ngủ khi lâu không ai truy cập. Lần mở đầu cần chờ khoảng 1 phút.

## Kiến trúc

```
Simulator (Render)  --HTTP polling-->  Consumer  -->  Buffer 72 giờ/trạm
                                                          |
                                         Feature builder (62 đặc trưng)
                                                          |
                                     Model (stacking) --> Forecast API --> Dashboard
                                                          |
                                         ForecastTracker: so dự báo với số đo thật
```

1. **Consumer** (`forecast_app/consumer.py`) gọi `GET /api/v1/live` để lấy `session_id` và `current_sequence`, rồi `GET /api/v1/live/events?after_sequence=N&limit=500` để lấy mọi sự kiện chưa thấy, không bỏ sót giờ nào, không trùng (loại trùng theo `sequence`).
2. Nếu simulator trả **410** (đã xóa sự kiện cũ), consumer đọc `oldest_available_sequence` và lấy lại từ đó.
3. Nếu **session đổi** hoặc **cycle đổi** (simulator phát lại từ 2013-03-01), buffer bị xóa vì thời gian nhảy ngược; tracker cũng được reset.
4. **Buffer** giữ tối đa 72 giờ gần nhất của mỗi trạm. Mỗi trạm cần ít nhất 25 giờ để đủ đặc trưng; trước đó trạng thái là `warming_up`.
5. **Feature builder** tạo đặc trưng giống hệt lúc huấn luyện (lag 1, 2, 3, 6, 12, 24; trung bình và độ lệch chuẩn trượt 3, 6, 12, 24 trên dữ liệu đã dịch 1 giờ; chất ô nhiễm khác; thời tiết; chu kỳ giờ, thứ, tháng). Điền giá trị thiếu bằng forward fill theo từng trạm, như lúc train.
6. **Model** dự báo PM2.5 của giờ kế tiếp. **ForecastTracker** lưu từng dự báo, khi giờ đó tới thì so với số đo thật để tính MAE, RMSE, độ lệch và so với baseline.

## Mô hình và kết quả

Mục tiêu: PM2.5 tại thời điểm t + 1 giờ. Chia dữ liệu theo thời gian 70% / 15% / 15% (train / validation / test) để không nhìn thấy tương lai. Thử 3 ứng viên: Random Forest, Voting, Stacking; chọn theo validation (**stacking_ensemble**), sau đó huấn luyện lại trên train + validation.

Baseline: `pm25_lag_1` (giờ sau bằng giờ này).

| Tập test (2016-07-24 → 2017-02-28) | MAE | RMSE | R² |
|---|---|---|---|
| Baseline pm25_lag_1 | 10.83 | 21.64 | 0.9454 |
| Mô hình stacking | 9.86 | 19.52 | 0.9556 |

MAE giảm khoảng 9% so với baseline. Kết quả theo từng trạm nằm trong `artifacts/metrics.json`; chạy `python -m training.evaluate` để tính lại và ghi `artifacts/evaluation.json`.

**Lưu ý trung thực:** simulator phát lại dữ liệu 2013–2017, trong đó phần lớn mô hình đã thấy lúc huấn luyện. Vì vậy sai số realtime hiển thị trên dashboard không phải ước lượng hoàn toàn độc lập. Con số đáng tin hơn là kết quả trên tập test ở trên.

## API

| Endpoint | Mô tả |
|---|---|
| `GET /` | Dashboard |
| `GET /health` | Trạng thái: `model_loaded`, `data_status` (`ready`, `warming_up`, `no_data`, `disconnected`), kết nối simulator, số trạm đủ dữ liệu, lỗi gần nhất |
| `GET /api/v1/status` | Trạng thái chi tiết của consumer và buffer |
| `GET /api/v1/model` | Thông tin và metrics của mô hình |
| `GET /stations` | Danh sách trạm |
| `GET /api/v1/forecasts/latest` | Dự báo giờ tới của tất cả trạm (trạm chưa đủ dữ liệu nằm trong `warming_up_stations`) |
| `GET /api/v1/forecasts/{station}` | Dự báo của một trạm |
| `GET /api/v1/observations/latest` | Quan trắc mới nhất của các trạm |
| `GET /api/v1/observations/{station}?limit=48` | Lịch sử quan trắc trong buffer |
| `GET /api/v1/errors?station=&limit=` | Sai số dự báo so với số đo thật (tổng, theo trạm, danh sách gần nhất) |
| `POST /api/v1/observations/poll-now` | Ép lấy dữ liệu từ simulator ngay |

Ví dụ:

```bash
curl https://airqualityforecastplatform.onrender.com/health
curl https://airqualityforecastplatform.onrender.com/api/v1/forecasts/latest
```

## Chạy trên máy

Cần Python 3.13.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn forecast_app.main:app --host 127.0.0.1 --port 8100 --env-file .env.forecast
```

Mở http://127.0.0.1:8100. Khoảng 1 phút đầu trạng thái là "Đang khởi động dữ liệu" vì cần thu thập 25 giờ mô phỏng.

Cấu hình trong `.env.forecast`: `OBSERVATION_HTTP_URL`, `OBSERVATION_API_PREFIX`, các khoảng thời gian polling, đường dẫn artifacts, `MODEL_VERSION`.

## Huấn luyện lại (không bắt buộc, model đã có sẵn trong `artifacts/`)

```powershell
python -m training.build_observations_parquet   # tạo data/observations.parquet từ dữ liệu UCI
python -m training.prepare_training_data        # tạo data/training_features.parquet
python -m training.train_models                 # huấn luyện, lưu model.joblib, feature_columns.json, metrics.json
python -m training.evaluate                     # đánh giá lại trên tập test
```

Thư mục `data/` không được đưa lên Git. Huấn luyện stacking cần nhiều RAM (khoảng vài GB).

## Kiểm thử

```powershell
python -m pytest tests -q
```

Các test chạy không cần mạng, dùng simulator giả: consumer không bỏ sót hay trùng sự kiện, xử lý 410, reset khi đổi session hoặc cycle, đặc trưng khi phục vụ bằng đặc trưng lúc huấn luyện và không rò rỉ tương lai, ForecastTracker.

## Triển khai trên Render

- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn forecast_app.main:app --host 0.0.0.0 --port $PORT --env-file .env.forecast`
- Biến môi trường khuyến nghị: `PYTHONWARNINGS=ignore::UserWarning`

Model đã được nén xuống khoảng 41 MB để nằm trong giới hạn của GitHub và bộ nhớ 512 MB của gói miễn phí.

## Cấu trúc thư mục

```
forecast_app/   ứng dụng FastAPI: consumer, buffer, feature_builder, predictor, state, main, giao diện (templates, static)
training/       chuẩn bị dữ liệu, huấn luyện, đánh giá
artifacts/     model.joblib, feature_columns.json, metrics.json
tests/         kiểm thử
```

## Giới hạn

- Chỉ dự báo 1 giờ tới.
- Mô hình không dùng hướng gió và không mã hóa trạm; một mô hình chung cho cả 12 trạm.
- Khuyến nghị sức khỏe trên dashboard là thông tin chung, không thay thế tư vấn y tế.
