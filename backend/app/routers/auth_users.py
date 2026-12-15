import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from fastapi import Request
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from ..auth import hash_pin, check_pin, make_token, current_user, require
from ..db import db, new_id, now, now_iso, audit
from ..crk_setup import crk
from ..logic import ROLES, get_settings, DEFAULT_SETTINGS
from ..config import ALLOWED_EMAIL_DOMAIN, SMTP_HOST

router = APIRouter(prefix="/api")


class LoginIn(BaseModel):
    userId: str
    pin: str


@router.get("/auth/users")
async def login_users():
    return await db.users.find({"active": True}, {"_id": 0, "id": 1, "name": 1, "role": 1}).sort("name").to_list(None)


@router.post("/auth/login")
async def login(body: LoginIn, request: Request):
    u = await db.users.find_one({"id": body.userId, "active": True}, {"_id": 0})
    if not u:
        await crk.record("gagal masuk", None, request, name=str(body.userId)[:60], detail="Nama tidak dikenal")
        raise HTTPException(404, "User tidak ditemukan")
    lu = u.get("lockedUntil")
    if lu and lu > now_iso():
        await crk.record("gagal masuk", u, request, detail="Akun terkunci")
        raise HTTPException(423, "Terlalu banyak PIN salah. Coba lagi dalam 15 menit.")
    if not check_pin(body.pin, u["pinHash"]):
        failed = (u.get("failed") or 0) + 1
        upd = {"failed": failed}
        if failed >= 5:
            upd = {"failed": 0, "lockedUntil": (now() + timedelta(minutes=15)).isoformat(timespec="seconds")}
        await db.users.update_one({"id": u["id"]}, {"$set": upd})
        await crk.record("gagal masuk", u, request, detail="PIN salah")
        raise HTTPException(401, f"PIN salah ({failed}/5)" if failed < 5 else "PIN salah 5 kali. Akun dikunci 15 menit.")
    await db.users.update_one({"id": u["id"]}, {"$set": {"failed": 0, "lockedUntil": None, "lastLogin": now_iso()}})
    u.pop("pinHash", None)
    await crk.record("masuk", u, request)
    return {"token": make_token(u), "user": u, "mustChangePin": bool(u.get("mustChangePin"))}


# ----------------------------------------------------------------- Lupa PIN / reset / ubah PIN
PIN_RE = re.compile(r"\d{4,8}")
_forgot_hits = defaultdict(deque)


def _rate(bucket, key, limit, window=3600):
    q = bucket[key]
    t = time.time()
    while q and t - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi nanti.")
    q.append(t)


def _ip(request: Request):
    return (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()


def _mask_email(e):
    if not e or "@" not in e:
        return ""
    n, d = e.split("@", 1)
    return (n[:2] + "•" * max(len(n) - 2, 2)) + "@" + d


class ForgotIn(BaseModel):
    userId: str


class ResetIn(BaseModel):
    userId: str
    code: str
    newPin: str


class ChangePinIn(BaseModel):
    oldPin: str
    newPin: str


@router.post("/auth/forgot")
async def forgot_pin(body: ForgotIn, request: Request):
    """Lupa PIN: kirim kode ke email kantor bila SMTP aktif, selain itu buat permintaan reset ke admin (Manager)."""
    _rate(_forgot_hits, _ip(request), 10)
    _rate(_forgot_hits, "u:" + body.userId, 3)
    u = await db.users.find_one({"id": body.userId, "active": True}, {"_id": 0})
    if not u:
        raise HTTPException(404, "User tidak ditemukan")
    from ..jobs import send_mail
    if SMTP_HOST and u.get("email"):
        code = f"{secrets.randbelow(10**6):06d}"
        await db.pin_resets.update_many({"userId": u["id"], "status": "open", "method": "email"}, {"$set": {"status": "replaced"}})
        await db.pin_resets.insert_one({"id": new_id(), "userId": u["id"], "method": "email", "status": "open", "codeHash": hash_pin(code),
                                        "expiresAt": (now() + timedelta(minutes=15)).isoformat(timespec="seconds"), "attempts": 0, "at": now_iso()})
        try:
            send_mail(u["email"], "[KOL Ledger] Kode reset PIN",
                      f"Halo {u['name']},\n\nKode reset PIN KOL Ledger: {code}\nBerlaku 15 menit. Abaikan email ini bila Anda tidak meminta reset.")
        except Exception:
            raise HTTPException(502, "Email gagal dikirim. Coba lagi atau minta reset ke admin.")
        await audit({"name": u["name"], "role": u["role"]}, "pin.forgot_email", u["id"])
        return {"method": "email", "email": _mask_email(u["email"])}
    if not await db.pin_resets.find_one({"userId": u["id"], "status": "open", "method": "admin"}):
        await db.pin_resets.insert_one({"id": new_id(), "userId": u["id"], "name": u["name"], "role": u["role"], "method": "admin",
                                        "status": "open", "at": now_iso()})
        await audit({"name": u["name"], "role": u["role"]}, "pin.forgot_request", u["id"])
    return {"method": "admin"}


@router.post("/auth/reset")
async def reset_pin(body: ResetIn, request: Request):
    _rate(_forgot_hits, "r:" + _ip(request), 20)
    if not PIN_RE.fullmatch(body.newPin or ""):
        raise HTTPException(400, "PIN baru harus 4–8 digit angka")
    r = await db.pin_resets.find_one({"userId": body.userId, "status": "open", "method": "email"}, {"_id": 0}, sort=[("at", -1)])
    if not r or r["expiresAt"] < now_iso():
        raise HTTPException(400, "Kode tidak berlaku atau sudah kedaluwarsa. Minta kode baru.")
    if r.get("attempts", 0) >= 5:
        await db.pin_resets.update_one({"id": r["id"]}, {"$set": {"status": "blocked"}})
        raise HTTPException(400, "Terlalu banyak kode salah. Minta kode baru.")
    if not check_pin((body.code or "").strip(), r["codeHash"]):
        await db.pin_resets.update_one({"id": r["id"]}, {"$inc": {"attempts": 1}})
        raise HTTPException(400, "Kode salah")
    u = await db.users.find_one({"id": body.userId, "active": True}, {"_id": 0})
    if not u:
        raise HTTPException(404, "User tidak ditemukan")
    await db.users.update_one({"id": u["id"]}, {"$set": {"pinHash": hash_pin(body.newPin), "failed": 0, "lockedUntil": None, "mustChangePin": False}})
    await db.pin_resets.update_many({"userId": u["id"], "status": "open"}, {"$set": {"status": "done", "doneAt": now_iso()}})
    await audit({"name": u["name"], "role": u["role"]}, "pin.reset_email", u["id"])
    return {"ok": True}


@router.post("/auth/change-pin")
async def change_pin(body: ChangePinIn, user=Depends(current_user)):
    u = await db.users.find_one({"id": user["id"]}, {"_id": 0})
    if not check_pin(body.oldPin, u["pinHash"]):
        raise HTTPException(400, "PIN lama salah")
    if not PIN_RE.fullmatch(body.newPin or ""):
        raise HTTPException(400, "PIN baru harus 4–8 digit angka")
    if body.newPin == body.oldPin:
        raise HTTPException(400, "PIN baru harus berbeda dari PIN lama")
    await db.users.update_one({"id": u["id"]}, {"$set": {"pinHash": hash_pin(body.newPin), "mustChangePin": False}})
    await audit(user, "pin.change", u["id"])
    return {"ok": True}


@router.get("/users/reset-requests")
async def reset_requests(user=Depends(require("Manager"))):
    return await db.pin_resets.find({"status": "open", "method": "admin"}, {"_id": 0}).sort("at", 1).to_list(None)


@router.post("/users/{uid}/temp-pin")
async def temp_pin(uid: str, user=Depends(require("Manager"))):
    """Manager membuat PIN sementara (6 digit) untuk user; user wajib ganti saat login berikutnya."""
    u = await db.users.find_one({"id": uid}, {"_id": 0})
    if not u:
        raise HTTPException(404, "User tidak ditemukan")
    if uid == user["id"]:
        raise HTTPException(400, "Gunakan menu Ubah PIN untuk akun Anda sendiri")
    pin = f"{secrets.randbelow(10**6):06d}"
    await db.users.update_one({"id": uid}, {"$set": {"pinHash": hash_pin(pin), "mustChangePin": True, "failed": 0, "lockedUntil": None}})
    await db.pin_resets.update_many({"userId": uid, "status": "open"}, {"$set": {"status": "done", "doneAt": now_iso(), "doneBy": user["name"]}})
    await audit(user, "pin.temp_by_admin", uid, after={"user": u["name"]})
    return {"ok": True, "tempPin": pin, "name": u["name"]}


@router.post("/users/{uid}/reset-requests/dismiss")
async def dismiss_reset(uid: str, user=Depends(require("Manager"))):
    await db.pin_resets.update_many({"userId": uid, "status": "open", "method": "admin"}, {"$set": {"status": "dismissed", "doneBy": user["name"], "doneAt": now_iso()}})
    await audit(user, "pin.request_dismissed", uid)
    return {"ok": True}


SELF_ROLES = ("KOL TL", "KOL Officer")
_reg_hits = defaultdict(deque)


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str
    role: str
    pin: str


def norm_email(e: str) -> str:
    return (e or "").strip().lower()


@router.get("/auth/register-info")
async def register_info():
    return {"domain": ALLOWED_EMAIL_DOMAIN, "roles": [{"value": "KOL TL", "label": "KOL Team Leader"}, {"value": "KOL Officer", "label": "KOL Officer"}]}


@router.post("/auth/register")
async def register(body: RegisterIn, request: Request):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    q = _reg_hits[ip]
    t = time.time()
    while q and t - q[0] > 3600:
        q.popleft()
    if len(q) >= 10:
        raise HTTPException(429, "Terlalu banyak percobaan pendaftaran. Coba lagi nanti.")
    q.append(t)
    email = norm_email(body.email)
    if not re.fullmatch(r"[a-z0-9._%+\-]+@" + re.escape(ALLOWED_EMAIL_DOMAIN), email):
        raise HTTPException(400, f"Hanya email @{ALLOWED_EMAIL_DOMAIN} yang bisa mendaftar")
    if body.role not in SELF_ROLES:
        raise HTTPException(400, "Role pendaftaran hanya KOL Team Leader atau KOL Officer")
    if not re.fullmatch(r"\d{4,8}", body.pin or ""):
        raise HTTPException(400, "PIN harus 4–8 digit angka")
    name = " ".join(body.name.split())
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        st = existing.get("status") or ("active" if existing.get("active") else "inactive")
        if st == "pending":
            raise HTTPException(409, "Email ini sudah mendaftar dan sedang menunggu approval admin")
        if st != "rejected":
            raise HTTPException(409, "Email ini sudah terdaftar. Silakan login atau hubungi admin.")
        await db.users.delete_one({"id": existing["id"]})  # boleh daftar ulang setelah ditolak
    if await db.users.find_one({"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}, "status": {"$ne": "rejected"}}):
        raise HTTPException(409, "Nama ini sudah dipakai. Tambahkan nama belakang/inisial.")
    doc = {"id": new_id(), "name": name, "email": email, "role": body.role, "requestedRole": body.role, "active": False,
           "status": "pending", "pinHash": hash_pin(body.pin), "registeredAt": now_iso(), "createdAt": now_iso(), "source": "self"}
    await db.users.insert_one(doc)
    await audit({"name": name, "role": "pendaftar"}, "user.register", doc["id"], after={"email": email, "role": body.role})
    return {"ok": True, "status": "pending", "message": "Pendaftaran terkirim. Akun aktif setelah di-approve admin."}


class ApproveIn(BaseModel):
    role: str | None = None
    reason: str = ""


@router.get("/users/pic")
async def pic_users(user=Depends(current_user)):
    """Daftar user yang bisa jadi PIC KOL/booking (untuk dropdown)."""
    return await db.users.find({"active": True, "role": {"$in": ["KOL Officer", "KOL TL", "Manager"]}},
                               {"_id": 0, "id": 1, "name": 1, "role": 1}).sort("name").to_list(None)


@router.get("/users/pending")
async def pending_users(user=Depends(require("Manager"))):
    return await db.users.find({"status": "pending"}, {"_id": 0, "pinHash": 0}).sort("registeredAt", 1).to_list(None)


@router.post("/users/{uid}/approve")
async def approve_user(uid: str, body: ApproveIn, user=Depends(require("Manager"))):
    u = await db.users.find_one({"id": uid, "status": "pending"}, {"_id": 0})
    if not u:
        raise HTTPException(404, "Pendaftaran tidak ditemukan / sudah diproses")
    role = body.role or u["role"]
    if role not in SELF_ROLES:
        raise HTTPException(400, "Role hanya KOL Team Leader atau KOL Officer")
    await db.users.update_one({"id": uid}, {"$set": {"status": "active", "active": True, "role": role, "approvedBy": user["name"], "approvedAt": now_iso()}})
    await audit(user, "user.approve", uid, after={"email": u.get("email"), "role": role})
    return {"ok": True}


@router.post("/users/{uid}/reject")
async def reject_user(uid: str, body: ApproveIn, user=Depends(require("Manager"))):
    u = await db.users.find_one({"id": uid, "status": "pending"}, {"_id": 0})
    if not u:
        raise HTTPException(404, "Pendaftaran tidak ditemukan / sudah diproses")
    if len(body.reason.strip()) < 3:
        raise HTTPException(400, "Alasan penolakan wajib diisi")
    await db.users.update_one({"id": uid}, {"$set": {"status": "rejected", "active": False, "rejectedBy": user["name"], "rejectedAt": now_iso(), "rejectReason": body.reason}})
    await audit(user, "user.reject", uid, after={"email": u.get("email")}, reason=body.reason)
    return {"ok": True}


@router.get("/auth/me")
async def me(user=Depends(current_user)):
    return user


class UserIn(BaseModel):
    name: str = Field(min_length=2)
    role: str
    pin: str | None = None
    email: str | None = ""
    active: bool = True


@router.get("/users")
async def list_users(user=Depends(require("Manager", "KOL TL"))):
    return await db.users.find({"status": {"$nin": ["pending", "rejected"]}}, {"_id": 0, "pinHash": 0}).sort("name").to_list(None)


@router.post("/users")
async def create_user(body: UserIn, user=Depends(require("Manager"))):
    if body.role not in ROLES:
        raise HTTPException(400, "Role tidak dikenal")
    if not body.pin or len(body.pin) < 4:
        raise HTTPException(400, "PIN minimal 4 digit")
    if body.email and await db.users.find_one({"email": body.email.strip().lower()}):
        raise HTTPException(409, "Email sudah dipakai user lain")
    doc = {"id": new_id(), "name": body.name, "role": body.role, "email": (body.email or "").strip().lower(), "active": body.active, "status": "active" if body.active else "inactive",
           "pinHash": hash_pin(body.pin), "createdAt": now_iso()}
    await db.users.insert_one(doc)
    await audit(user, "user.create", doc["id"], after={"name": body.name, "role": body.role})
    doc.pop("_id", None); doc.pop("pinHash")
    return doc


@router.put("/users/{uid}")
async def update_user(uid: str, body: UserIn, user=Depends(require("Manager"))):
    target = await db.users.find_one({"id": uid}, {"_id": 0})
    if target and target.get("role") == "Manager" and (body.role != "Manager" or not body.active):
        others = await db.users.count_documents({"role": "Manager", "active": True, "id": {"$ne": uid}})
        if not others:
            raise HTTPException(400, "Tidak bisa menonaktifkan/mengubah Manager terakhir — buat Manager lain dulu")
    if body.role not in ROLES:
        raise HTTPException(400, "Role tidak dikenal")
    upd = {"name": body.name, "role": body.role, "email": (body.email or "").strip().lower(), "active": body.active,
           "status": "active" if body.active else "inactive"}
    if body.pin:
        if not PIN_RE.fullmatch(body.pin):
            raise HTTPException(400, "PIN harus 4–8 digit angka")
        upd["pinHash"] = hash_pin(body.pin)
        upd["failed"] = 0
        upd["lockedUntil"] = None
        upd["mustChangePin"] = uid != user["id"]
    r = await db.users.update_one({"id": uid}, {"$set": upd})
    if not r.matched_count:
        raise HTTPException(404, "User tidak ditemukan")
    await audit(user, "user.update", uid, after={k: v for k, v in upd.items() if k != "pinHash"})
    return {"ok": True}


@router.get("/settings")
async def read_settings(user=Depends(current_user)):
    return await get_settings()


def validate_settings(s):
    def num(k, lo=0, hi=None):
        v = s.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < lo or (hi is not None and v > hi):
            raise HTTPException(400, f"Nilai {k} tidak valid")
    for k in ("monthlyKolPagu", "approvalThresholdRp", "aovRp"):
        num(k)
    num("gmBlended", 0, 1)
    for k in ("erFlagLow", "erFlagHigh", "viewsFlagRatio"):
        num(k, 0, 1)
    if s["erFlagLow"] >= s["erFlagHigh"]:
        raise HTTPException(400, "Flag ER rendah harus lebih kecil dari flag ER tinggi")
    for k in ("reportSubmitDays", "reportFinalDays"):
        num(k, 1, 60)
    if s["reportSubmitDays"] > s["reportFinalDays"]:
        raise HTTPException(400, "Hari submit report tidak boleh melebihi hari final/lock")
    t = s.get("tierThresholds") or {}
    try:
        seq = [float(t["Nano"]), float(t["Micro"]), float(t["Macro"]), float(t["Mega"])]
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "Batas follower tier tidak lengkap")
    if not all(a < b for a, b in zip(seq, seq[1:])):
        raise HTTPException(400, "Batas follower tier harus naik: Nano < Micro < Macro < Mega")
    if not isinstance(s.get("benchmarks"), dict):
        raise HTTPException(400, "Benchmark tidak valid")
    ka = s.get("kolApproval") or {}
    mv = ka.get("minViewsPctFollowers")
    if not isinstance(mv, (int, float)) or not 0 <= mv <= 1:
        raise HTTPException(400, "Indikator: % views minimal harus 0–100%")
    for t, v in (ka.get("maxCpm") or {}).items():
        if not isinstance(v, (int, float)) or v < 0:
            raise HTTPException(400, f"Indikator: CPM maksimal {t} tidak valid")


@router.put("/settings")
async def write_settings(body: dict, user=Depends(require("Manager"))):
    before = await get_settings()
    allowed = set(DEFAULT_SETTINGS.keys()) - {"id"}
    upd = {k: v for k, v in body.items() if k in allowed}
    validate_settings({**before, **upd})
    await db.settings.update_one({"id": "settings"}, {"$set": upd}, upsert=True)
    await audit(user, "settings.update", "settings", before={k: before.get(k) for k in upd}, after=upd)
    return await get_settings()


@router.get("/meta")
async def meta(user=Depends(current_user)):
    from ..logic import CATEGORIES, METRIC_LABELS, TIERS, STATUSES, SNAP_DAYS
    return {"categories": CATEGORIES, "metricLabels": METRIC_LABELS, "tiers": TIERS, "statuses": STATUSES,
            "roles": ROLES, "snapDays": SNAP_DAYS}
