"""Glue KOL Dashboard → modul standar crk_activity (Yang baru + Log aktivitas, 15 Des 2026)."""
from .auth import current_user
from .crk_activity import CRKActivity
from .db import db
from .logic import ROLES

# Pembaruan fitur, terbaru di atas. Tambahkan entri setiap rilis fitur (perubahan teks kecil tidak perlu).
UPDATES = [
    {"id": "2026-12-15-log", "date": "2026-12-15", "title": "Yang baru & Log aktivitas",
     "body": "Pembaruan aplikasi kini tampil saat Anda masuk, dan semua riwayatnya ada di ikon lonceng di header. "
             "Manager bisa membuat pengumuman untuk peran tertentu dan melihat Log aktivitas: siapa masuk, kapan, "
             "dari perangkat apa, dan halaman yang dibuka.",
     "link": None, "roles": None},
    {"id": "2026-12-10-direksi", "date": "2026-12-10", "title": "Report Direksi",
     "body": "Menu Report Direksi: 6 slide (ringkasan, tren, rincian kategori & tier, perlu perhatian, catatan meeting) "
             "dengan Cetak / PDF. Catatan meeting disimpan per bulan.",
     "link": "/direksi", "roles": ["Manager", "Direksi"]},
]

PAGES = {"/": "Ringkasan", "/direksi": "Report Direksi", "/tugas": "Tugas", "/campaign": "Campaign",
         "/campaign/:id": "Detail campaign", "/pipeline": "Pipeline", "/booking/:id": "Detail booking",
         "/input": "Input konten", "/kol": "Daftar KOL", "/kol/:id": "Detail KOL", "/budget": "Budget",
         "/pembayaran": "Pembayaran", "/laporan": "Laporan", "/pengaturan": "Pengaturan", "/login": "Masuk"}

crk = CRKActivity(
    app_name="KOL Dashboard", db=lambda: db, user_dep=current_user,
    ident=lambda u: (u.get("id"), u.get("name"), u.get("role")),
    is_admin=lambda u: u.get("role") == "Manager",
    can_view_log=lambda u: u.get("role") == "Manager",
    roles={r: r for r in ROLES}, updates=UPDATES, page_labels=PAGES)
