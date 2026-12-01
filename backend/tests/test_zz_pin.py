"""Lupa PIN, PIN sementara admin, wajib ganti PIN, ubah PIN, reset via kode email."""
import os
from datetime import datetime, timedelta, timezone
import bcrypt
import httpx
import pymongo

B = os.getenv("BASE", "http://localhost:8001")
c = httpx.Client(base_url=B, timeout=60)
mdb = pymongo.MongoClient(os.getenv("MONGO_URL", "mongodb://127.0.0.1:27017"))[os.getenv("TEST_DB", "kol_test")]


def uid(n):
    return next(x["id"] for x in c.get("/api/auth/users").json() if x["name"] == n)


def login(n, p):
    return c.post("/api/auth/login", json={"userId": uid(n), "pin": p})


def hdr(r):
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_pin_flows():
    M = hdr(login("Marketing Manager", "123456"))
    dimas = uid("Dimas")
    # 1. lupa PIN tanpa SMTP -> permintaan ke admin (sekali saja walau diulang)
    assert c.post("/api/auth/forgot", json={"userId": dimas}).json()["method"] == "admin"
    assert c.post("/api/auth/forgot", json={"userId": dimas}).json()["method"] == "admin"
    reqs = c.get("/api/users/reset-requests", headers=M).json()
    assert len([r for r in reqs if r["userId"] == dimas]) == 1
    assert any(r["userId"] == dimas for r in c.get("/api/tasks", headers=M).json()["pinResets"])
    # bukan Manager tidak boleh
    TL = hdr(login("Agoy", "1234"))
    assert c.post(f"/api/users/{dimas}/temp-pin", headers=TL).status_code == 403
    # 2. Manager buat PIN sementara -> login wajib ganti PIN
    r = c.post(f"/api/users/{dimas}/temp-pin", headers=M).json()
    tmp = r["tempPin"]; assert len(tmp) == 6 and tmp.isdigit()
    assert not c.get("/api/users/reset-requests", headers=M).json()
    assert login("Dimas", "1234").status_code == 401  # PIN lama tidak berlaku
    lr = login("Dimas", tmp); assert lr.status_code == 200 and lr.json()["mustChangePin"] is True
    D = hdr(lr)
    assert c.post("/api/auth/change-pin", json={"oldPin": "0000", "newPin": "5678"}, headers=D).status_code == 400
    assert c.post("/api/auth/change-pin", json={"oldPin": tmp, "newPin": "12"}, headers=D).status_code == 400
    assert c.post("/api/auth/change-pin", json={"oldPin": tmp, "newPin": "5678"}, headers=D).status_code == 200
    lr = login("Dimas", "5678"); assert lr.status_code == 200 and lr.json()["mustChangePin"] is False
    # 3. reset via kode email (simulasi dokumen kode)
    code = "482915"
    exp = (datetime.now(timezone(timedelta(hours=7))) + timedelta(minutes=15)).isoformat(timespec="seconds")
    mdb.pin_resets.insert_one({"id": "uji-email", "userId": dimas, "method": "email", "status": "open",
                               "codeHash": bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode(), "expiresAt": exp, "attempts": 0,
                               "at": datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="seconds")})
    assert c.post("/api/auth/reset", json={"userId": dimas, "code": "000000", "newPin": "2468"}).status_code == 400
    assert c.post("/api/auth/reset", json={"userId": dimas, "code": code, "newPin": "2468"}).status_code == 200
    assert login("Dimas", "2468").status_code == 200
    assert c.post("/api/auth/reset", json={"userId": dimas, "code": code, "newPin": "1111"}).status_code == 400  # kode sekali pakai
    # 4. reset membuka kunci akun
    for _ in range(5):
        login("Dimas", "0000")
    assert login("Dimas", "2468").status_code == 423
    tmp2 = c.post(f"/api/users/{dimas}/temp-pin", headers=M).json()["tempPin"]
    assert login("Dimas", tmp2).status_code == 200
    # 5. Manager tidak bisa temp-pin dirinya sendiri
    assert c.post(f"/api/users/{uid('Marketing Manager')}/temp-pin", headers=M).status_code == 400
