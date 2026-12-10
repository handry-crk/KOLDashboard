"""Report Direksi: bahan meeting per bulan dalam bentuk slide, catatan meeting, dan API bentuk standar.

Semua angka berasal dari reporting.direksi() yang dipakai halaman Ringkasan Direksi, jadi tidak ada rumus baru.
Bentuk /public-metrics/direksi sama di semua app crkgroup.app supaya report.crkgroup.app cukup satu connector.
"""
import calendar
import hmac
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from .. import reporting as R
from ..auth import require
from ..config import REPORT_HUB_API_KEY
from ..db import audit, db, month_of, now_iso, today
from .reports import check_key

router = APIRouter(prefix="/api")
NOTE_FIELDS = ("highlights", "issues", "decisions")
APP_KEY = "kol"
VIEWERS = ("Manager", "Direksi")


class NotesIn(BaseModel):
    highlights: str = Field("", max_length=4000)
    issues: str = Field("", max_length=4000)
    decisions: str = Field("", max_length=4000)


def _month(m: str | None) -> str:
    m = (m or "").strip() or month_of(today())
    try:
        if len(m) != 7 or m[4] != "-":
            raise ValueError
        date(int(m[:4]), int(m[5:7]), 1)
    except ValueError:
        raise HTTPException(422, "Bulan tidak valid. Pakai format 2026-11.")
    return m


def shift_month(month: str, n: int) -> str:
    idx = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def month_range(month: str):
    y, m = int(month[:4]), int(month[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


async def get_notes(month: str) -> dict:
    doc = await db.direksi_notes.find_one({"month": month}, {"_id": 0}) or {}
    return {**{f: doc.get(f, "") for f in NOTE_FIELDS}, "updatedAt": doc.get("updatedAt", ""), "updatedBy": doc.get("updatedBy", "")}


def _metrics(t: dict, p: dict, running: bool) -> list:
    def m(key, label, unit, better, flow=True, scale=1, digits=None):
        def v(x):
            if x is None:
                return None
            x = x * scale
            return round(x, digits) if digits is not None else x
        return {"key": key, "label": label, "unit": unit, "agg": "sum" if flow else "last", "better": better, "value": v(t.get(key)), "prev": v(p.get(key)),
                "target": None, "partial": bool(running and flow), "note": ""}
    return [
        m("pagu", "Pagu KOL", "Rp", "none", flow=False),
        m("committed", "Committed", "Rp", "none"),
        m("paid", "Sudah dibayar", "Rp", "none"),
        m("contents", "Konten tayang", "", "up"),
        m("views", "Views", "", "up"),
        m("revenueDirect", "Revenue DIRECT", "Rp", "up"),
        m("roiDirect", "ROI DIRECT", "x", "up", digits=2),
        m("compliance", "Report compliance", "%", "up", scale=100, digits=1),
        m("noReport", "Booking tanpa report", "", "down"),
    ]


def _attention(d: dict) -> list:
    out = []
    for f in d["flags"]:
        red = any(x["level"] == "red" for x in f["flags"])
        who = " · ".join(x for x in (f.get("kol"), f.get("campaign")) if x)
        out.append({"level": "bad" if red else "warn", "title": who or "Catatan",
                    "detail": "; ".join(x["label"] for x in f["flags"]) + (f" (nilai Rp{int(f['cost']):,})".replace(",", ".") if f.get("cost") else "") + "."})
    for line in (d["insights"].get("summary") or []):
        out.append({"level": "warn", "title": "Ringkasan", "detail": line})
    return out[:25]


async def build_report(month: str) -> dict:
    prev_month = shift_month(month, -1)
    d = await R.direksi(month)
    p = await R.direksi(prev_month)
    first, last = month_range(month)
    running = last >= today()
    return {
        "app": APP_KEY, "month": month, "prevMonth": prev_month, "from": first.isoformat(), "to": last.isoformat(), "today": today().isoformat(),
        "isCurrent": first <= today() <= last, "running": running, "gm": d["gm"],
        "metrics": _metrics(d["tiles"], p["tiles"], running), "tiles": d["tiles"],
        "categories": d["categories"], "tiers": d["tiers"], "top": d["top"], "bottom": d["bottom"], "weekly": d["weekly"],
        "insights": d["insights"], "attention": _attention(d), "flagCount": len(d["flags"]),
        "notes": await get_notes(month),
    }


@router.get("/direksi/report")
async def direksi_report(month: str | None = None, user=Depends(require(*VIEWERS))):
    r = await build_report(_month(month))
    r["canEdit"] = user["role"] == "Manager"
    return r


@router.put("/direksi/notes")
async def save_notes(body: NotesIn, month: str | None = None, user=Depends(require("Manager"))):
    month = _month(month)
    before = await get_notes(month)
    data = {f: getattr(body, f).strip() for f in NOTE_FIELDS}
    meta = {"updatedAt": now_iso(), "updatedBy": user["name"]}
    await db.direksi_notes.update_one({"month": month}, {"$set": {"month": month, **data, **meta}}, upsert=True)
    await audit(user, "direksi.notes", month, {f: before[f] for f in NOTE_FIELDS}, data)
    return {**data, **meta}


@router.get("/public-metrics/direksi")
async def public_direksi(month: str | None = None, to: str = "", x_api_key: str = Header(default="")):
    """Bentuk standar untuk report.crkgroup.app. Pakai `month`, atau `to` (tanggal) untuk bulan yang memuatnya."""
    if not (REPORT_HUB_API_KEY and hmac.compare_digest(x_api_key, REPORT_HUB_API_KEY)):
        check_key(x_api_key)
    month = _month(month or to[:7])
    r = await build_report(month)
    pfirst, plast = month_range(r["prevMonth"])
    return {
        "app": APP_KEY, "granularity": "month",
        "period": {"from": r["from"], "to": r["to"], "running": r["running"]},
        "prev": {"from": pfirst.isoformat(), "to": plast.isoformat()},
        "metrics": r["metrics"], "attention": r["attention"], "notes": r["notes"], "asOf": now_iso(),
    }
