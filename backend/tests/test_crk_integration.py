"""Integrasi Yang baru + Log aktivitas di KOL Dashboard (tanpa MongoDB asli: motor diganti mongomock_motor)."""
import os
import sys

import pytest

mm = pytest.importorskip("mongomock_motor")


@pytest.fixture(scope="module")
def client():
    import motor.motor_asyncio as ma
    ma.AsyncIOMotorClient = lambda *a, **k: mm.AsyncMongoMockClient()
    os.environ["FRONTEND_DIST"] = "/nonexistent"
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from app.auth import hash_pin
    from app.db import db
    from app.main import app

    async def seed():
        await db.users.insert_one({"id": "m1", "name": "Mgr", "role": "Manager", "active": True, "pinHash": hash_pin("1234")})
        await db.users.insert_one({"id": "o1", "name": "Ofc", "role": "KOL Officer", "active": True, "pinHash": hash_pin("1234")})
    c = TestClient(app)
    c.__enter__()
    c.portal.call(seed)
    yield c
    c.__exit__(None, None, None)


def tok(c, uid):
    r = c.post("/api/auth/login", json={"userId": uid, "pin": "1234"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_login_logged_and_access(client):
    assert client.post("/api/auth/login", json={"userId": "o1", "pin": "9999"}).status_code == 401
    mh, oh = tok(client, "m1"), tok(client, "o1")
    assert client.get("/api/crk/activity", headers=oh).status_code == 403
    rows = client.get("/api/crk/activity", headers=mh).json()
    kinds = [(r["user"], r["kind"]) for r in rows]
    assert ("Ofc", "gagal masuk") in kinds and ("Mgr", "masuk") in kinds and ("Ofc", "masuk") in kinds
    assert "ip" in rows[0]
    u = client.get("/api/crk/updates", headers=oh).json()
    assert u["unread"] >= 1 and all(i["id"] != "2026-12-10-direksi" for i in u["items"])
    assert client.post("/api/crk/announcements", json={"title": "Tes", "body": "Isi tes"}, headers=oh).status_code == 403
    assert client.post("/api/crk/announcements", json={"title": "Tes", "body": "Isi tes"}, headers=mh).status_code == 201
