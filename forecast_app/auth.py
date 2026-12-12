# File: forecast_app/auth.py
"""Đăng ký / đăng nhập đơn giản: SQLite + mật khẩu băm PBKDF2 + phiên lưu bằng cookie.

Phần lưu trữ (UserStore) chỉ dùng thư viện chuẩn nên test được mà không cần fastapi.
Dashboard vẫn xem được khi chưa đăng nhập; tài khoản dùng để lưu trạm yêu thích.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
COOKIE_NAME = "pm25_session"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PBKDF2_ITERATIONS = 240_000


def default_db_path() -> Path:
    return Path(os.getenv("AUTH_DB_PATH", str(ROOT_DIR / "data" / "users.db")))


class AuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def hash_password(password: str, salt: bytes | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class UserStore:
    def __init__(
        self,
        path: str | Path | None = None,
        session_days: int = 14,
        max_failures: int = 5,
        lock_seconds: float = 300.0,
        clock: Callable[[], float] = time.time,
    ):
        self.path = Path(path) if path else default_db_path()
        self.session_seconds = session_days * 86400
        self.max_failures = max_failures
        self.lock_seconds = lock_seconds
        self._clock = clock
        self._failures: dict[str, list[float]] = {}
        self._dummy_hash = hash_password("khong-ai-dung-mat-khau-nay")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = self._connect()
        try:
            with db:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL,
                        username_key TEXT NOT NULL UNIQUE,
                        pw_hash TEXT NOT NULL,
                        favorite_station TEXT,
                        created_at REAL NOT NULL)"""
                )
                db.execute(
                    """CREATE TABLE IF NOT EXISTS sessions (
                        token_hash TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL,
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL)"""
                )
        finally:
            db.close()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.path), timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return db

    def _run(self, sql: str, args: tuple = (), *, write: bool = False, one: bool = False):
        """Mở kết nối, chạy một câu lệnh, ĐÓNG kết nối (sqlite3 'with' không tự đóng)."""
        db = self._connect()
        try:
            with db:
                cur = db.execute(sql, args)
                if write:
                    return cur.lastrowid
                return cur.fetchone() if one else cur.fetchall()
        finally:
            db.close()

    @staticmethod
    def _public(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "username": row["username"], "favorite_station": row["favorite_station"]}

    # ---------- kiểm tra đầu vào ----------
    @staticmethod
    def _check_username(username: str) -> str:
        username = (username or "").strip()
        if not USERNAME_RE.match(username):
            raise AuthError(422, "Tên đăng nhập gồm 3–32 ký tự: chữ không dấu, số, dấu . _ -")
        return username

    @staticmethod
    def _check_password(password: str, username: str = "") -> None:
        if not isinstance(password, str) or len(password) < 8:
            raise AuthError(422, "Mật khẩu cần ít nhất 8 ký tự")
        if len(password) > 128:
            raise AuthError(422, "Mật khẩu tối đa 128 ký tự")
        if username and password.lower() == username.lower():
            raise AuthError(422, "Mật khẩu không được trùng tên đăng nhập")

    # ---------- tài khoản ----------
    def register(self, username: str, password: str) -> dict:
        username = self._check_username(username)
        self._check_password(password, username)
        pw = hash_password(password)
        try:
            new_id = self._run(
                "INSERT INTO users (username, username_key, pw_hash, created_at) VALUES (?,?,?,?)",
                (username, username.lower(), pw, self._clock()),
                write=True,
            )
        except sqlite3.IntegrityError:
            raise AuthError(409, "Tên đăng nhập đã có người dùng") from None
        return self._public(self._run("SELECT * FROM users WHERE id=?", (new_id,), one=True))

    def _locked(self, key: str) -> bool:
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if now - t < self.lock_seconds]
        self._failures[key] = recent
        return len(recent) >= self.max_failures

    def authenticate(self, username: str, password: str) -> dict:
        key = (username or "").strip().lower()
        if self._locked(key):
            raise AuthError(429, "Nhập sai quá nhiều lần, thử lại sau vài phút")
        row = self._run("SELECT * FROM users WHERE username_key=?", (key,), one=True)
        stored = row["pw_hash"] if row else self._dummy_hash  # tốn thời gian như nhau dù có tài khoản hay không
        ok = verify_password(password or "", stored)
        if not row or not ok:
            self._failures.setdefault(key, []).append(self._clock())
            raise AuthError(401, "Sai tên đăng nhập hoặc mật khẩu")
        self._failures.pop(key, None)
        return self._public(row)

    # ---------- phiên ----------
    def create_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        self._run("DELETE FROM sessions WHERE expires_at < ?", (now,), write=True)
        self._run(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (_token_hash(token), user_id, now, now + self.session_seconds),
            write=True,
        )
        return token

    def user_for_token(self, token: str | None) -> dict | None:
        if not token:
            return None
        row = self._run(
            """SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash=? AND s.expires_at>=?""",
            (_token_hash(token), self._clock()),
            one=True,
        )
        return self._public(row) if row else None

    def end_session(self, token: str | None) -> None:
        if token:
            self._run("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),), write=True)

    def set_favorite(self, user_id: int, station: str | None) -> dict:
        if station is not None:
            station = station.strip()
            if not station or len(station) > 64:
                raise AuthError(422, "Tên trạm không hợp lệ")
        self._run("UPDATE users SET favorite_station=? WHERE id=?", (station, user_id), write=True)
        row = self._run("SELECT * FROM users WHERE id=?", (user_id,), one=True)
        if not row:
            raise AuthError(404, "Không tìm thấy tài khoản")
        return self._public(row)


def build_auth_router(store: UserStore, get_stations: Callable[[], list[str]] = lambda: []):
    """Gắn vào FastAPI: app.include_router(build_auth_router(store, lambda: buffer.list_stations()))."""
    from fastapi import APIRouter, Cookie, HTTPException, Request, Response
    from pydantic import BaseModel

    class Credentials(BaseModel):
        username: str
        password: str

    class FavoriteBody(BaseModel):
        station: str | None = None

    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

    def _out(user: dict) -> dict:
        return {"username": user["username"], "favorite_station": user["favorite_station"]}

    def _fail(e: AuthError) -> HTTPException:
        return HTTPException(status_code=e.status, detail=e.message)

    def _start_session(request: Request, response: Response, user: dict) -> None:
        token = store.create_session(user["id"])
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=store.session_seconds,
            httponly=True,
            samesite="lax",
            secure=(proto == "https" or request.url.scheme == "https"),
            path="/",
        )

    @router.post("/register")
    def register(body: Credentials, request: Request, response: Response):
        try:
            user = store.register(body.username, body.password)
        except AuthError as e:
            raise _fail(e) from None
        _start_session(request, response, user)
        return {"user": _out(user)}

    @router.post("/login")
    def login(body: Credentials, request: Request, response: Response):
        try:
            user = store.authenticate(body.username, body.password)
        except AuthError as e:
            raise _fail(e) from None
        _start_session(request, response, user)
        return {"user": _out(user)}

    @router.post("/logout")
    def logout(response: Response, session: str | None = Cookie(default=None, alias=COOKIE_NAME)):
        store.end_session(session)
        response.delete_cookie(COOKIE_NAME, path="/")
        return {"ok": True}

    @router.get("/me")
    def me(session: str | None = Cookie(default=None, alias=COOKIE_NAME)):
        user = store.user_for_token(session)
        return {"user": _out(user) if user else None}

    @router.put("/favorite")
    def favorite(body: FavoriteBody, session: str | None = Cookie(default=None, alias=COOKIE_NAME)):
        user = store.user_for_token(session)
        if not user:
            raise HTTPException(status_code=401, detail="Cần đăng nhập")
        known = get_stations()
        if body.station is not None and known and body.station not in known:
            raise HTTPException(status_code=404, detail="Không có trạm này")
        try:
            updated = store.set_favorite(user["id"], body.station)
        except AuthError as e:
            raise _fail(e) from None
        return {"user": _out(updated)}

    return router
