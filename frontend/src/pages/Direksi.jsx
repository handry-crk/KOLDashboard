import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { Dot, ErrorBox, EvidenceBadge, Loading, MonthPicker, TierBadge, useApi, useToast } from '../components/ui'
import { dateTime, monthLabel, num, pct, rp, rpShort, short, thisMonth, times } from '../fmt'

const TOTAL = 6
const PRINT_CSS = `@media print {
  @page { size: A4 landscape; margin: 9mm }
  html, body { background: white !important }
  .dk-slide { break-after: page; break-inside: avoid; border: 0 !important; background: white !important; min-height: 0 !important; margin: 0 !important; padding: 0 !important; box-shadow: none !important; animation: none !important }
  .dk-slide:last-of-type { break-after: auto }
  /* Animasi baris tabel milik app mulai dari transparan; di cetakan harus langsung terlihat. */
  .dk-slide tbody tr, .dk-slide * { animation: none !important }
  .dk-slide tbody tr { opacity: 1 !important }
  .dk-slide .overflow-x-auto { overflow: visible !important }
  .dk-slide .th, .dk-slide .td { padding: 4px 6px !important; font-size: 10px !important }
}`
const STATUS_TEXT = { green: 'Sesuai benchmark', amber: 'Waspada', red: 'Di atas benchmark', grey: 'Belum ada data' }
const SM = 'hidden sm:table-cell print:table-cell'
/** Tabel report: kolom bertanda `sm` disembunyikan di HP supaya tidak perlu digeser ke samping; tampil lagi di layar lebar dan cetakan. */
function Table({ head, children }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-brand-line">
      <table className="w-full border-collapse">
        <thead><tr>{head.map((h, i) => <th key={i} className={`th ${h?.right ? 'text-right' : ''} ${h?.sm ? SM : ''}`}>{h?.label ?? h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s)

const val = (m, v = m.value) => (v == null ? '–' : m.unit === 'Rp' ? rpShort(v) : m.unit === '%' ? v.toLocaleString('id-ID', { maximumFractionDigits: 1 }) + '%' : m.unit === 'x' ? times(v) : m.key === 'views' ? short(v) : num(v))

/** Naik/turun dibanding bulan sebelumnya; selalu dengan teks, warna hanya bila arah baik/buruknya jelas. */
function Delta({ m, prevLabel }) {
  if (m.value == null) return <span className="text-xs text-ink/60">Belum ada data bulan ini</span>
  if (m.prev == null) return <span className="text-xs text-ink/60">{prevLabel}: belum ada data</span>
  // Bulan berjalan belum sebanding dengan bulan penuh; persen terhadap nol menyesatkan: tampilkan angka pembanding saja.
  if (m.partial || (m.unit !== '%' && m.unit !== 'x' && m.prev <= 0)) return <span className="text-xs text-ink/60">{prevLabel}: {val(m, m.prev)}{m.partial ? ' (sebulan penuh)' : ''}</span>
  const diff = m.value - m.prev
  if (diff === 0) return <span className="text-xs text-ink/60">Sama dengan {prevLabel}</span>
  const up = diff > 0
  const size = m.unit === '%' ? `${Math.abs(diff).toLocaleString('id-ID', { maximumFractionDigits: 1 })} poin` : m.unit === 'x' ? times(Math.abs(diff)) : pct(Math.abs(diff) / Math.abs(m.prev), 1)
  const good = m.better === 'none' ? null : up === (m.better === 'up')
  return (
    <span className={`text-xs font-bold ${good === true ? 'text-ok' : good === false ? 'text-brand' : 'text-ink'}`}>
      {up ? '▲ Naik' : '▼ Turun'} {size} <span className="font-normal text-ink/60">vs {prevLabel} ({val(m, m.prev)})</span>
    </span>
  )
}

function Slide({ n, active, showAll, kicker, title, children }) {
  return (
    <section data-testid={`slide-${n}`} aria-hidden={!active && !showAll}
      className={`dk-slide card flex-col p-5 sm:p-8 ${active || showAll ? 'flex' : 'hidden print:flex'} ${showAll ? 'mb-5' : 'min-h-[calc(100dvh-330px)] sm:min-h-[calc(100dvh-300px)]'}`}>
      <header className="mb-5 flex items-end justify-between gap-4 border-b-2 border-brand pb-3">
        <div className="min-w-0">
          <div className="text-[11px] font-bold uppercase tracking-[.12em] text-ink/60">{kicker}</div>
          <h2 className="text-2xl font-extrabold leading-tight text-brand-deep sm:text-3xl">{title}</h2>
        </div>
        <div className="whitespace-nowrap text-xs tabular-nums text-ink/60">{n} / {TOTAL}</div>
      </header>
      <div className="min-h-0 flex-1">{children}</div>
    </section>
  )
}

const Tag = ({ children }) => <span className="inline-flex rounded-full border border-brand-line bg-white px-2 py-0.5 text-[11px] font-semibold">{children}</span>

function Big({ m, prevLabel }) {
  const bad = m.key === 'noReport' && m.value > 0
  return (
    <div className="rounded-xl border border-brand-line bg-brand-soft/60 p-4" data-testid={`big-${m.key}`}>
      <div className="text-xs font-semibold text-ink/60 sm:text-sm">{m.label}</div>
      <div className={`my-2 whitespace-nowrap text-[clamp(1.35rem,3vw,2.3rem)] font-extrabold leading-none tabular-nums ${bad ? 'text-brand' : 'text-ink'}`}>{val(m)}</div>
      <Delta m={m} prevLabel={prevLabel} />
    </div>
  )
}

/** Biaya vs revenue DIRECT per minggu tayang. Tanpa library grafik supaya hasil cetak sama dengan layar. */
function Weekly({ data }) {
  const max = Math.max(1, ...data.flatMap((d) => [d.spend || 0, d.revenueDirect || 0]))
  const h = (v) => `${v ? Math.max(3, Math.round((v / max) * 100)) : 0}%`
  return (
    <div>
      <div className="flex h-48 items-end gap-2 border-b border-brand-line sm:h-60 sm:gap-5" role="img" aria-label="Biaya dan revenue DIRECT per minggu">
        {data.map((d) => (
          <div key={d.week} className="flex h-full min-w-0 flex-1 items-end justify-center gap-1">
            <div className="w-1/2 max-w-[44px] rounded-t-sm bg-[#2F6DB5]" style={{ height: h(d.spend) }} title={`Biaya ${rp(d.spend)}`} />
            <div className="w-1/2 max-w-[44px] rounded-t-sm bg-brand" style={{ height: h(d.revenueDirect) }} title={`Revenue DIRECT ${rp(d.revenueDirect)}`} />
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-2 sm:gap-5">
        {data.map((d) => (
          <div key={d.week} className="min-w-0 flex-1 text-center">
            <div className="text-xs font-semibold">{d.label}</div>
            <div className="truncate text-[11px] tabular-nums text-[#2F6DB5]">{rpShort(d.spend)}</div>
            <div className="truncate text-[11px] tabular-nums text-brand">{rpShort(d.revenueDirect)}</div>
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink/60">
        <span><span className="mr-1.5 inline-block h-3 w-3 bg-[#2F6DB5] align-middle" />Biaya (angka pertama)</span>
        <span><span className="mr-1.5 inline-block h-3 w-3 bg-brand align-middle" />Revenue DIRECT (angka kedua)</span>
        <span>Minggu dihitung dari tanggal tayang pertama tiap booking.</span>
      </div>
    </div>
  )
}

function Notes({ month, notes, canEdit, onSaved }) {
  const toast = useToast()
  const [f, setF] = useState(notes)
  const [busy, setBusy] = useState(false)
  useEffect(() => { setF(notes) }, [notes, month])
  const dirty = ['highlights', 'issues', 'decisions'].some((k) => (f[k] || '') !== (notes[k] || ''))
  const save = async () => {
    setBusy(true)
    try { onSaved(await api(`/api/direksi/notes?month=${month}`, { method: 'PUT', body: { highlights: f.highlights, issues: f.issues, decisions: f.decisions } })); toast('Catatan meeting tersimpan') }
    catch (e) { toast(e.message, 'err') }
    setBusy(false)
  }
  const box = (k, label, hint) => (
    <div className="min-w-0">
      <label className="mb-1 block text-sm font-bold" htmlFor={`note-${k}`}>{label}</label>
      <textarea id={`note-${k}`} className="input min-h-[150px] w-full print:hidden disabled:bg-brand-soft" maxLength={4000} placeholder={canEdit ? hint : 'Belum diisi'} value={f[k] || ''} disabled={!canEdit}
        onChange={(e) => setF((p) => ({ ...p, [k]: e.target.value }))} />
      <div className="hidden min-h-[60px] whitespace-pre-wrap break-words text-sm print:block">{f[k] || '–'}</div>
    </div>
  )
  return (
    <div>
      <div className="grid gap-4 md:grid-cols-3 print:grid-cols-3">
        {box('highlights', 'Sorotan', 'Hal utama yang disampaikan ke direksi')}
        {box('issues', 'Kendala', 'Hambatan dan support yang dibutuhkan')}
        {box('decisions', 'Keputusan', 'Keputusan direksi, pemilik, dan tenggat')}
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs text-ink/60">{notes.updatedAt ? `Terakhir disimpan ${dateTime(notes.updatedAt)} oleh ${notes.updatedBy}.` : 'Belum ada catatan untuk bulan ini.'}{!canEdit && ' Catatan diisi Marketing Manager.'}</span>
        {canEdit && <button className="btn-primary no-print" onClick={save} disabled={busy || !dirty}>{busy ? 'Menyimpan…' : dirty ? 'Simpan catatan' : 'Tersimpan'}</button>}
      </div>
    </div>
  )
}

export default function Direksi() {
  const [month, setMonth] = useState(thisMonth())
  const [idx, setIdx] = useState(0)
  const [showAll, setShowAll] = useState(false)
  const [isFull, setIsFull] = useState(false)
  const root = useRef(null)
  const { data: d, error, setData } = useApi(`/api/direksi/report?month=${month}`)

  const go = useCallback((n) => setIdx((i) => Math.max(0, Math.min(TOTAL - 1, typeof n === 'function' ? n(i) : n))), [])
  useEffect(() => {
    const onKey = (e) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return
      if (['ArrowRight', 'PageDown'].includes(e.key)) { e.preventDefault(); go((i) => i + 1) }
      else if (['ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); go((i) => i - 1) }
    }
    const onFs = () => setIsFull(!!document.fullscreenElement)
    window.addEventListener('keydown', onKey); document.addEventListener('fullscreenchange', onFs)
    return () => { window.removeEventListener('keydown', onKey); document.removeEventListener('fullscreenchange', onFs) }
  }, [go])
  const toggleFull = () => { try { document.fullscreenElement ? document.exitFullscreen() : root.current?.requestFullscreen?.() } catch { /* browser tidak mendukung */ } }

  const ready = d && d.month === month
  const slide = (n) => ({ n, active: idx === n - 1, showAll })
  const prevLabel = ready ? cap(monthLabel(d.prevMonth)) : ''
  const M = ready ? Object.fromEntries(d.metrics.map((m) => [m.key, m])) : {}
  const cats = ready ? d.categories.filter((c) => c.planned || c.spend || c.bookings) : []
  const tiers = ready ? d.tiers.filter((t) => t.bookings) : []
  const LVL = { bad: ['border-brand', 'Perlu tindakan'], warn: ['border-warn', 'Perlu dicek'] }
  const R = ({ children, bad, sm }) => <td className={`td num text-right ${bad ? 'font-bold text-brand' : ''} ${sm ? SM : ''}`}>{children}</td>

  return (
    <div ref={root} className={isFull ? 'overflow-y-auto bg-white p-4' : ''}>
      <style>{PRINT_CSS}</style>
      <div className="no-print">
        <h1 className="text-xl font-extrabold">Report Direksi</h1>
        <p className="mb-3 text-sm text-ink/60">Bahan meeting direksi per bulan. Semua angka sama dengan halaman Ringkasan.</p>
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <MonthPicker value={month} onChange={(m) => { setMonth(m); go(0) }} />
          <div className="inline-flex items-center rounded-xl border border-brand-line bg-white">
            <button className="h-10 w-10 text-lg disabled:opacity-40" onClick={() => go((i) => i - 1)} disabled={showAll || idx === 0} aria-label="Slide sebelumnya">‹</button>
            <span className="w-14 text-center text-xs tabular-nums" data-testid="slide-pos">{showAll ? 'semua' : `${idx + 1} / ${TOTAL}`}</span>
            <button className="h-10 w-10 text-lg disabled:opacity-40" onClick={() => go((i) => i + 1)} disabled={showAll || idx === TOTAL - 1} aria-label="Slide berikutnya">›</button>
          </div>
          <button className="btn-ghost" onClick={() => setShowAll((s) => !s)}>{showAll ? 'Mode slide' : 'Lihat semua'}</button>
          <button className="btn-ghost !hidden md:!inline-flex" onClick={toggleFull}>{isFull ? 'Keluar layar penuh' : 'Layar penuh'}</button>
          <button className="btn-primary" onClick={() => window.print()} disabled={!ready}>Cetak / PDF</button>
        </div>
      </div>
      <ErrorBox msg={error} />
      {!ready ? (!error && <Loading />) : (
        <>
          <Slide {...slide(1)} kicker="Cimol Bojot AA · KOL Ledger" title="Ringkasan Periode">
            <div className="mb-4 flex flex-wrap gap-2">
              <Tag>Periode: {cap(monthLabel(d.month))}</Tag>
              <Tag>Pembanding: {prevLabel}</Tag>
              <Tag>Data per {d.today.split('-').reverse().join('/')}</Tag>
              {d.isCurrent && <Tag>Bulan berjalan</Tag>}
            </div>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 print:grid-cols-3" data-testid="direksi-tiles">
              {['pagu', 'committed', 'revenueDirect', 'roiDirect', 'views', 'compliance'].map((k) => M[k] && <Big key={k} m={M[k]} prevLabel={prevLabel} />)}
            </div>
            <p className="mt-4 text-sm text-ink/60">
              Sudah dibayar <b className="text-ink">{val(M.paid)}</b> · Konten tayang <b className="text-ink">{val(M.contents)}</b> · Booking tanpa report H+7 <b className={M.noReport?.value ? 'text-brand' : 'text-ink'}>{val(M.noReport)}</b>.
              {' '}ROI DIRECT = gross margin dari revenue DIRECT dibagi biaya (GM {pct(d.gm, 0)}); revenue ASSISTED tidak ikut dihitung.
            </p>
          </Slide>

          <Slide {...slide(2)} kicker="Rincian" title="Per Kategori KOL">
            {!cats.length ? <p className="text-sm text-ink/60">Belum ada plan maupun booking di bulan ini.</p> : (
              <Table head={['Kategori', { label: 'Plan', right: true, sm: true }, { label: 'Biaya', right: true }, { label: 'KOL', right: true, sm: true }, { label: 'Views', right: true, sm: true }, { label: 'CPV', right: true, sm: true }, { label: 'Outcome', right: true, sm: true }, { label: 'Biaya/outcome', right: true, sm: true }, { label: 'Rev DIRECT', right: true, sm: true }, { label: 'ROI DIRECT', right: true }, { label: 'Status', sm: true }]}>
                {cats.map((c) => (
                  <tr key={c.category} className="border-t border-brand-line">
                    <td className="td"><span className="font-semibold">{c.category}</span> <EvidenceBadge e={c.evidence} />
                      <div className="mt-0.5 text-xs text-ink/60 sm:hidden print:hidden"><Dot c={c.status} /> {STATUS_TEXT[c.status] || '–'} · plan {rpShort(c.planned)} · {num(c.kols)} KOL{c.costPerOutcome != null ? ` · ${rp(c.costPerOutcome)} per ${c.outcomeLabel.toLowerCase()}` : ''}</div></td>
                    <R sm>{rpShort(c.planned)}</R><R bad={c.planned > 0 && c.spend > c.planned}>{rpShort(c.spend)}</R><R sm>{num(c.kols)}</R><R sm>{short(c.views)}</R>
                    <R sm bad={c.cpv != null && c.benchCpv != null && c.cpv > c.benchCpv * 1.5}>{c.cpv == null ? '–' : rp(c.cpv)}</R>
                    <R sm>{c.outcome ? `${num(c.outcome)} ${c.outcomeLabel.toLowerCase()}` : '–'}</R><R sm>{c.costPerOutcome == null ? '–' : rp(c.costPerOutcome)}</R>
                    <R sm>{rpShort(c.revenueDirect)}</R><R>{times(c.roiDirect)}</R>
                    <td className={`td whitespace-nowrap text-xs ${SM}`}><Dot c={c.status} /> {STATUS_TEXT[c.status] || '–'}</td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="mt-2 text-xs text-ink/60">Status membandingkan biaya per outcome (atau CPV) dengan benchmark kategori dan tier. <span className="no-print sm:hidden">Kolom lain tampil di layar lebar dan di cetakan.</span></p>
          </Slide>

          <Slide {...slide(3)} kicker="Rincian" title="Per Tier & KOL Teratas">
            <div className="grid gap-6 lg:grid-cols-2 print:grid-cols-2">
              <div className="min-w-0">
                <h3 className="mb-2 text-sm font-bold">Per tier</h3>
                {!tiers.length ? <p className="text-sm text-ink/60">Belum ada booking bulan ini.</p> : (
                  <Table head={['Tier', { label: 'Booking', right: true, sm: true }, { label: 'Biaya', right: true }, { label: 'Porsi biaya', right: true }, { label: 'CPV', right: true, sm: true }, { label: 'Porsi rev', right: true }]}>
                    {tiers.map((t) => (
                      <tr key={t.tier} className="border-t border-brand-line"><td className="td"><TierBadge t={t.tier} /></td><R sm>{num(t.bookings)}</R><R>{rpShort(t.spend)}</R><R>{pct(t.spendShare, 0)}</R><R sm>{t.cpv == null ? '–' : rp(t.cpv)}</R><R>{pct(t.revenueShare, 0)}</R></tr>
                    ))}
                  </Table>
                )}
                {d.insights.tier && <p className="mt-2 text-sm">{d.insights.tier}</p>}
              </div>
              <div className="min-w-0">
                <h3 className="mb-2 text-sm font-bold">KOL paling efisien <span className="font-normal text-ink/60">(report lengkap, biaya per outcome vs benchmark)</span></h3>
                {!d.top.length ? <p className="text-sm text-ink/60">Belum ada booking dengan report lengkap bulan ini.</p> : (
                  <ol className="space-y-1.5 text-sm">{d.top.map((k, i) => (
                    <li key={k.bookingId} className="flex flex-wrap items-baseline justify-between gap-x-3 border-b border-brand-line pb-1.5"><span className="min-w-0"><b>{i + 1}. {k.kol}</b> <span className="text-ink/60">· {k.tier} · {k.category}</span></span><span className="whitespace-nowrap tabular-nums">{k.costPerOutcome == null ? '–' : rp(k.costPerOutcome)} / {k.outcomeLabel.toLowerCase()}</span></li>
                  ))}</ol>
                )}
                {d.bottom.length > 0 && <>
                  <h3 className="mb-2 mt-4 text-sm font-bold">Paling tidak efisien</h3>
                  <ol className="space-y-1.5 text-sm">{d.bottom.map((k) => (
                    <li key={k.bookingId} className="flex flex-wrap items-baseline justify-between gap-x-3 border-b border-brand-line pb-1.5"><span className="min-w-0"><b>{k.kol}</b> <span className="text-ink/60">· {k.tier} · {k.category}</span></span><span className="whitespace-nowrap tabular-nums text-brand">{k.costPerOutcome == null ? '–' : rp(k.costPerOutcome)} / {k.outcomeLabel.toLowerCase()}</span></li>
                  ))}</ol>
                </>}
              </div>
            </div>
          </Slide>

          <Slide {...slide(4)} kicker="Tren" title="Biaya vs Revenue DIRECT per Minggu">
            {!d.weekly.length ? <p className="text-sm text-ink/60">Belum ada konten yang tayang di bulan ini.</p> : <Weekly data={d.weekly} />}
            {d.insights.weekly && <p className="mt-3 text-sm">{d.insights.weekly}</p>}
          </Slide>

          <Slide {...slide(5)} kicker="Tindak lanjut" title="Perlu Perhatian">
            {!d.attention.length ? <p className="text-sm">Tidak ada booking bermasalah, budget kategori di atas 90%, atau campaign tanpa Gate di bulan ini.</p> : (
              <ul className="grid gap-2 lg:grid-cols-2 print:grid-cols-2" data-testid="direksi-attention">
                {d.attention.map((a, i) => (
                  <li key={i} className={`rounded-r-md border-l-4 bg-brand-soft/60 px-3 py-2 ${LVL[a.level]?.[0] || 'border-brand-line'}`}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2"><span className="text-sm font-bold">{a.title}</span><span className="text-[11px] font-bold text-ink/60">{LVL[a.level]?.[1]}</span></div>
                    <div className="text-sm">{a.detail}</div>
                  </li>
                ))}
              </ul>
            )}
            {d.flagCount > 25 && <p className="mt-2 text-xs text-ink/60">Hanya 25 butir pertama yang ditampilkan dari {d.flagCount} tanda; sisanya ada di halaman Ringkasan.</p>}
          </Slide>

          <Slide {...slide(6)} kicker="Penutup" title="Catatan & Keputusan Meeting">
            <Notes month={d.month} notes={d.notes} canEdit={d.canEdit} onSaved={(n) => setData({ ...d, notes: n })} />
          </Slide>

          {!showAll && (
            <div className="no-print mt-3 flex justify-center gap-1.5" role="tablist" aria-label="Pilih slide">
              {Array.from({ length: TOTAL }, (_, i) => (
                <button key={i} role="tab" aria-selected={i === idx} aria-label={`Slide ${i + 1}`} onClick={() => go(i)} className="flex h-6 items-center px-1">
                  <span className={`block h-2.5 rounded-full transition-all ${i === idx ? 'w-7 bg-brand' : 'w-2.5 bg-brand-line'}`} />
                </button>
              ))}
            </div>
          )}
          <p className="no-print mt-2 hidden text-center text-[11px] text-ink/60 md:block">Tombol panah ← → di keyboard untuk pindah slide.</p>
        </>
      )}
    </div>
  )
}
