import pytest

from forecast_app.auth import AuthError, UserStore, hash_password, verify_password


@pytest.fixture
def store(tmp_path):
    t = {"now": 1000.0}
    s = UserStore(tmp_path / "u.db", clock=lambda: t["now"])
    s.t = t
    return s


def test_hash_and_verify():
    h = hash_password("matkhau123")
    assert verify_password("matkhau123", h)
    assert not verify_password("sai-mat-khau", h)
    assert not verify_password("x", "rac")


def test_register_login_and_case_insensitive(store):
    u = store.register("Huong", "matkhau123")
    assert u["username"] == "Huong" and u["favorite_station"] is None
    assert store.authenticate("huong", "matkhau123")["id"] == u["id"]
    with pytest.raises(AuthError) as e:
        store.register("HUONG", "matkhau456")
    assert e.value.status == 409


@pytest.mark.parametrize(
    "name,pw",
    [("ab", "matkhau123"), ("co dau", "matkhau123"), ("huong", "ngan"), ("huonghuong", "HuongHuong")],
)
def test_validation(store, name, pw):
    with pytest.raises(AuthError) as e:
        store.register(name, pw)
    assert e.value.status == 422


def test_wrong_password_and_lockout(store):
    store.register("huong", "matkhau123")
    for _ in range(5):
        with pytest.raises(AuthError) as e:
            store.authenticate("huong", "sai")
        assert e.value.status == 401
    with pytest.raises(AuthError) as e:
        store.authenticate("huong", "matkhau123")
    assert e.value.status == 429
    store.t["now"] += 301
    assert store.authenticate("huong", "matkhau123")["username"] == "huong"


def test_session_lifecycle(store):
    u = store.register("huong", "matkhau123")
    token = store.create_session(u["id"])
    assert store.user_for_token(token)["username"] == "huong"
    assert store.user_for_token("khong-co") is None
    assert store.user_for_token(None) is None
    store.end_session(token)
    assert store.user_for_token(token) is None
    token2 = store.create_session(u["id"])
    store.t["now"] += 15 * 86400
    assert store.user_for_token(token2) is None


def test_favorite(store):
    u = store.register("huong", "matkhau123")
    assert store.set_favorite(u["id"], "Dongsi")["favorite_station"] == "Dongsi"
    assert store.authenticate("huong", "matkhau123")["favorite_station"] == "Dongsi"
    assert store.set_favorite(u["id"], None)["favorite_station"] is None
    with pytest.raises(AuthError):
        store.set_favorite(u["id"], "   ")


def test_routes(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from forecast_app.auth import build_auth_router

    app = FastAPI()
    app.include_router(build_auth_router(UserStore(tmp_path / "r.db"), lambda: ["Dongsi", "Shunyi"]))
    c = TestClient(app)
    assert c.get("/api/v1/auth/me").json() == {"user": None}
    assert c.put("/api/v1/auth/favorite", json={"station": "Dongsi"}).status_code == 401
    r = c.post("/api/v1/auth/register", json={"username": "huong", "password": "matkhau123"})
    assert r.status_code == 200 and r.json()["user"]["username"] == "huong"
    assert c.get("/api/v1/auth/me").json()["user"]["username"] == "huong"
    assert c.put("/api/v1/auth/favorite", json={"station": "Nowhere"}).status_code == 404
    assert c.put("/api/v1/auth/favorite", json={"station": "Dongsi"}).json()["user"]["favorite_station"] == "Dongsi"
    c.post("/api/v1/auth/logout")
    assert c.get("/api/v1/auth/me").json() == {"user": None}
    assert c.post("/api/v1/auth/login", json={"username": "huong", "password": "sai-sai-sai"}).status_code == 401
    r = c.post("/api/v1/auth/login", json={"username": "huong", "password": "matkhau123"})
    assert r.json()["user"]["favorite_station"] == "Dongsi"
