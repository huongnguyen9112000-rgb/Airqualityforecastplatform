# File: forecast_app/consumer.py
"""Consumer của shared session (Dự án 3-0).

Mỗi vòng lặp:
1. GET /api/v1/live          -> lấy session_id và current_sequence
2. Nếu session_id đổi        -> xoá buffer, backfill lại từ đầu
3. GET /api/v1/live/events?after_sequence=N&limit=500 -> lấy MỌI sự kiện chưa thấy
4. Nếu server trả 410        -> đọc oldest_available_sequence rồi lấy lại từ đó
5. Nếu cycle đổi (replay lại từ 2013-03-01) -> xoá buffer vì thời gian nhảy ngược
"""
import asyncio
from datetime import datetime, timezone
from typing import Any

from forecast_app.buffer import StationObservationBuffer

EVENTS_LIMIT = 500  # giới hạn của API


class ObservationConsumer:
    def __init__(
        self,
        base_url: str,
        buffer: StationObservationBuffer,
        poll_interval_seconds: float = 3.0,
        timeout_seconds: float = 60.0,
        api_prefix: str = "/api/v1",
        backfill_events: int = 72,
        client: Any | None = None,
    ) -> None:
        self.api_url = f"{base_url.rstrip('/')}{api_prefix}"
        self.buffer = buffer
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds
        self.backfill_events = max(1, min(backfill_events, EVENTS_LIMIT))
        self._client = client  # cho phép thay client khi test

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

        self.session_id: str | None = None
        self.cycle: int | None = None
        self.last_sequence: int | None = None
        self.last_source_datetime: str | None = None
        self.connected: bool = False
        self.last_poll_at: datetime | None = None
        self.last_error: str | None = None
        self.total_events: int = 0

    # ---------- HTTP ----------
    async def _get(self, client: Any, path: str, params: dict[str, Any] | None = None):
        return await client.get(f"{self.api_url}{path}", params=params)

    def _reset_stream(self, reason: str) -> None:
        self.buffer.clear()
        self.last_sequence = None
        self.last_source_datetime = None

    # ---------- xử lý sự kiện ----------
    def _ingest_event(self, event: dict[str, Any]) -> int:
        seq = event.get("sequence")
        if seq is None:
            return 0
        if self.last_sequence is not None and seq <= self.last_sequence:
            return 0  # trùng hoặc cũ: bỏ qua theo (session_id, sequence)

        cycle = event.get("cycle")
        if cycle is not None and self.cycle is not None and cycle != self.cycle:
            # Replay quay lại 2013-03-01: dữ liệu cũ không còn liền mạch với dữ liệu mới.
            self.buffer.clear()
        if cycle is not None:
            self.cycle = cycle

        source_dt = event.get("source_datetime")
        count = 0
        for obs in event.get("observations", []):
            if not isinstance(obs, dict) or "station" not in obs:
                continue
            # source_datetime nằm ở envelope, phải gắn vào từng bản ghi trạm.
            self.buffer.add_observation({**obs, "source_datetime": source_dt})
            count += 1

        self.last_sequence = int(seq)
        self.last_source_datetime = source_dt
        self.total_events += 1
        return count

    async def _fetch_events(self, client: Any, after_sequence: int) -> list[dict[str, Any]]:
        params = {"after_sequence": after_sequence, "limit": EVENTS_LIMIT}
        resp = await self._get(client, "/live/events", params)
        if resp.status_code == 410:
            # Sự kiện đã bị xoá khỏi bộ nhớ của server: bắt đầu từ cái cũ nhất còn lại.
            detail = resp.json().get("detail", {})
            oldest = int(detail.get("oldest_available_sequence", 0))
            resp = await self._get(
                client, "/live/events", {"after_sequence": oldest - 1, "limit": EVENTS_LIMIT}
            )
        resp.raise_for_status()
        payload = resp.json()
        sid = payload.get("session_id")
        if sid and self.session_id and sid != self.session_id:
            # Session đổi ngay giữa hai lệnh gọi: để vòng sau xử lý từ đầu.
            self.session_id = None
            return []
        return payload.get("events", [])

    async def _poll_with_client(self, client: Any) -> int:
        live = await self._get(client, "/live")
        live.raise_for_status()
        info = live.json()
        sid = info.get("session_id")
        current_seq = info.get("current_sequence")

        if sid != self.session_id:
            # Session mới (hoặc lần đầu): xoá sạch và backfill.
            self._reset_stream(reason="new_session")
            self.session_id = sid
            self.cycle = None

        if self.last_sequence is not None:
            after = self.last_sequence
        elif current_seq is not None:
            after = max(int(current_seq) - self.backfill_events, -1)
        else:
            after = -1

        ingested = 0
        # Có thể còn nhiều hơn 500 sự kiện mới: lặp tới khi hết.
        for _ in range(20):
            events = await self._fetch_events(client, after)
            if not events:
                break
            events.sort(key=lambda e: e.get("sequence", 0))
            for ev in events:
                ingested += self._ingest_event(ev)
            after = self.last_sequence if self.last_sequence is not None else after
            if len(events) < EVENTS_LIMIT:
                break

        self.connected = True
        self.last_poll_at = datetime.now(timezone.utc)
        self.last_error = None
        return ingested

    async def poll_once(self) -> int:
        try:
            if self._client is not None:
                return await self._poll_with_client(self._client)
            import httpx  # import trễ để module vẫn import được khi test không có httpx

            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                return await self._poll_with_client(client)
        except Exception as exc:  # noqa: BLE001
            self.connected = False
            self.last_error = f"{type(exc).__name__}: {exc}"
            return 0

    # ---------- vòng lặp nền ----------
    async def _run_loop(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            await self.poll_once()
            # Lỗi thì lùi dần (tối đa 30 giây), thành công thì về nhịp bình thường.
            if self.connected:
                backoff = 1.0
                wait = self.poll_interval_seconds
            else:
                wait = min(backoff, 30.0)
                backoff = min(backoff * 2, 30.0)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait)
            except asyncio.TimeoutError:
                continue

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            await self._task
            self._task = None