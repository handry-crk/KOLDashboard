# KOL Ledger — CRK / Cimol Bojot AA

Dashboard akuntabilitas KOL campaign: listing KOL & tier, booking per kategori objective (Regular Visit, Frozen, NPL, Info Lokasi, Keranjang Kuning, TikTok GO), report wajib H+1/H+3/H+7 dengan screenshot, budget guard, approval, antrean pelunasan Finance, dan laporan direksi (PDF/Excel).

Stack: **FastAPI + MongoDB (Motor) + React (Vite, Tailwind, Recharts)**. Satu service: backend menyajikan API di `/api` sekaligus build frontend.

## Aturan yang ditegakkan sistem
| Aturan | Di mana |
|---|---|
| Tanpa report H+7 yang di-approve KOL TL → tidak bisa dilunasi | `POST /api/bookings/{id}/pay` (override hanya Manager + alasan tertulis, tercatat audit) |
| KPI wajib per kategori; 0 boleh, kosong tidak; screenshot wajib | `POST /api/snapshots` |
| DIRECT / ASSISTED / EXPOSURE tidak pernah dijumlah jadi satu ROI | `logic.py`, `reporting.py` |
| Campaign ≤ sisa plan kategori; total plan ≤ pagu bulanan | `campaigns.py`, `data.py` |
| Booking ≤ sisa budget campaign; Macro/Mega atau ≥ batas → approval Manager; campaign ≥ batas → Gate GO/GWC | `bookings.py` |
| Metrik terkunci setelah H+7 (H+30 untuk snapshot H30); ubah hanya KOL TL + alasan | `services.py`, `contents.py` |
| POSTED tanpa H+7 setelah 7 hari → otomatis REPORT_DUE | `services.refresh_statuses` |
| Tier otomatis dari follower; override KOL TL + alasan | `logic.kol_tier`, `kols.py` |
| Semua perubahan penting tercatat | koleksi `audit`, menu Laporan → Audit log |

Benchmark CPV/ER/cost per outcome/ROAS = *angka ilustrasi*; ubah di Pengaturan setelah 8 minggu data.

## Pendaftaran akun tim KOL
- Link untuk tim: `https://<domain>/daftar` (juga tombol "Daftar akun baru" di halaman login).
- Hanya email `@citarasakuliner.com` (ubah lewat variable `ALLOWED_EMAIL_DOMAIN`), role **KOL Team Leader** atau **KOL Officer**, PIN 4–8 angka.
- Akun berstatus *menunggu* dan tidak muncul di daftar login sampai **Manager** menekan Approve di Pengaturan → Pendaftar (atau dari menu Tugas). Manager bisa mengganti role saat approve, atau menolak dengan alasan.
- Catatan: v1 tidak mengirim email verifikasi, jadi approval admin adalah pengamannya — pastikan nama & email memang anggota tim.

## Lupa PIN
- Di layar PIN ada tautan **Lupa PIN?**
  - **SMTP aktif** (variable `SMTP_*` diisi) dan user punya email: kode 6 digit dikirim ke email, berlaku 15 menit, maks. 5 kali salah, sekali pakai; user membuat PIN baru sendiri.
  - **SMTP belum aktif**: permintaan masuk ke Manager (menu Tugas & Pengaturan → Permintaan reset PIN). Manager menekan *Buat PIN sementara* (6 digit, tampil sekali + tombol salin pesan WA). User login dengan PIN itu dan **wajib** membuat PIN baru.
- Manager juga bisa *Reset PIN* siapa saja dari tabel User; PIN yang diset admin selalu wajib diganti saat login.
- Semua user bisa **Ubah PIN** (header di PC, menu ☰ Lainnya di HP).
- Darurat (Manager satu-satunya lupa PIN & SMTP belum aktif): isi variable `RESET_PIN_USER=<nama persis>` dan `RESET_PIN=<4–8 digit>` di Railway, redeploy, login, ganti PIN, lalu **hapus** kedua variable.

## Jalankan lokal
```bash
# MongoDB lokal di 27017
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload --port 8001
cd ../frontend && npm install && npm run dev      # http://localhost:5173 (proxy /api → 8001)
```
Login pertama: **Marketing Manager**, PIN dari `BOOTSTRAP_PIN` (default `123456` — ganti!).
Pengaturan → Pemeliharaan → **Isi data contoh** (hanya DB kosong) membuat user Agoy (KOL TL), Rina & Dimas (Officer), Sari (Finance), Direksi CRK — semua PIN `1234` — plus 30 KOL fiktif, 8 campaign, ~40 booking, dan penjualan outlet 75 hari. Jangan jalankan di produksi.

## Deploy ke Railway
1. Push folder ini ke repo GitHub privat (mis. `crk-kol-ledger`).
2. Railway → **New Project → Deploy from GitHub repo**. Railway membaca `railway.json` + `Dockerfile` (build frontend lalu backend dalam satu image).
3. Database: **+ New → Database → MongoDB** (plugin Railway) lalu set `MONGO_URL=${{MongoDB.MONGO_URL}}`, atau pakai MongoDB Atlas (backup otomatis lebih aman).
4. **Volume**: service → Settings → Volumes → mount path `/data` (menyimpan screenshot insight & backup JSON).
5. **Variables**: salin dari `.env.example` — minimal `MONGO_URL`, `DB_NAME`, `JWT_SECRET`, `BOOTSTRAP_PIN`, `PUBLIC_METRICS_API_KEY`.
6. Settings → Networking → **Generate Domain** (atau custom domain `kol.cimolbojotaa.com`).
7. Buka domain → login Marketing Manager → ganti PIN, buat user tim, isi Budget plan bulan berjalan, import outlet & penjualan (CSV) di Pengaturan.

Job terjadwal (WIB, butuh `ENABLE_JOBS=1` dan 1 replica): cek status & kunci 00.10 · reminder officer 09.00 · digest Senin 08.00 · draft Review M+1 tgl 3 · backup Minggu 02.00. Email hanya terkirim bila `SMTP_*` diisi.

## Format import CSV (pemisah `,` atau `;`)
- Outlet: `code,name,area`
- Penjualan harian (export Metabase): `date,outletCode,revenueRp,transactions[,sku:MOZZA,...]` — dipakai untuk uplift ASSISTED (window D0–D+6; Info Lokasi D0–D+13; baseline = rata-rata hari yang sama 4 minggu sebelumnya).

## Integrasi (header `X-API-Key`)
- `GET /api/public-metrics/kol?week=YYYY-MM-DD` → angka tab 8 Meeting Input Pack
- `GET /api/public-metrics/kol-codes` → kode unik KOL aktif (untuk promoCode Stamp Bojot / kasir)
- `GET /api/public-metrics/direksi?month=YYYY-MM` → format standar Report Direksi untuk report.crkgroup.app (angka, butir perlu perhatian, catatan meeting)

## Test
```bash
cd backend
DB_NAME=kol_test ENABLE_JOBS=0 PUBLIC_METRICS_API_KEY=testkey uvicorn app.main:app --port 8001 &
BASE=http://localhost:8001 pytest -q tests/     # 14 acceptance + test aturan, penyesuaian & PIN; DB harus kosong
```

## Belum termasuk (iterasi berikutnya)
Import otomatis TikTok Shop Affiliate / TikTok GO / voucher marketplace, halaman brief publik untuk KOL, reminder WhatsApp (Fonnte), estimator pra-booking, cek status post otomatis, tampilan QBR.

## Report Direksi (menu standar crkgroup.app)

Halaman `/direksi` (role Manager dan Direksi) menyajikan bahan meeting direksi per bulan dalam 6 slide: Ringkasan Periode, Per Kategori KOL, Per Tier & KOL Teratas, Biaya vs Revenue DIRECT per Minggu, Perlu Perhatian, Catatan & Keputusan Meeting. Bisa dicetak ke PDF (A4 landscape, satu slide per halaman).

- Semua angka diambil dari `reporting.direksi()`, fungsi yang sama dengan halaman Ringkasan; tidak ada rumus baru.
- Bulan berjalan tidak dibandingkan dalam persen dengan bulan sebelumnya untuk metrik akumulatif; hanya angka pembanding yang ditampilkan.
- Catatan meeting (Sorotan, Kendala, Keputusan) diisi Manager, tersimpan per bulan di koleksi `direksi_notes`, ikut backup.
- API: `GET /api/direksi/report?month=`, `PUT /api/direksi/notes?month=`, `GET /api/public-metrics/direksi?month=` (header `X-API-Key` = `REPORT_HUB_API_KEY` khusus Report Hub, atau `PUBLIC_METRICS_API_KEY`).
