// S1(간단 검색) → S2 단지 분석 → S3 호가 판정 (설계 6-2). 주소는 해시: #/c/{id}?area= · #/c/{id}/judge?area=&floor=
import { useEffect, useMemo, useState } from 'react'
import { api, type Flow, type Judgment, type Meta, type Profile, type Trades, type ComplexItem, type FloorRow } from './api'
import { JUDGMENT, T } from './copy'
import { parseAsking, won } from './format'
import './App.css'

type Route = { page: 'search' } | { page: 'complex' | 'judge'; id: string; area?: number; floor?: number }

function parse(hash: string): Route {
  const m = hash.match(/^#\/c\/([^/?]+)(\/judge)?(?:\?(.*))?$/)
  if (!m) return { page: 'search' }
  const p = new URLSearchParams(m[3] ?? '')
  const num = (k: string) => (p.get(k) ? Number(p.get(k)) : undefined)
  return { page: m[2] ? 'judge' : 'complex', id: decodeURIComponent(m[1]), area: num('area'), floor: num('floor') }
}

const go = (h: string) => { window.location.hash = h }

function useRoute(): Route {
  const [r, setR] = useState(() => parse(window.location.hash))
  useEffect(() => {
    const f = () => { setR(parse(window.location.hash)); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])
  return r
}

function useLoad<T>(f: () => Promise<T>, deps: unknown[]): { data?: T; error?: boolean; reload: () => void } {
  const [state, setState] = useState<{ data?: T; error?: boolean }>({})
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    setState({})
    f().then((data) => live && setState({ data }), () => live && setState({ error: true }))
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n])
  return { ...state, reload: () => setN(n + 1) }
}

function Status({ error, reload }: { error?: boolean; reload: () => void }) {
  return error
    ? <p role="alert">{T.error} <button onClick={reload}>{T.retry}</button></p>
    : <p aria-busy="true">{T.loading}</p>
}

export default function App() {
  const route = useRoute()
  const meta = useLoad(() => api.meta(), [])
  return (
    <div className="app">
      <header>
        <a href="#/" className="brand">{T.service}</a>
        <span className="scope">{T.scope}</span>
      </header>
      <main>
        {route.page === 'search' && <Search />}
        {route.page === 'complex' && <ComplexPage id={route.id} area={route.area} />}
        {route.page === 'judge' && <JudgePage id={route.id} area={route.area} floor={route.floor} />}
      </main>
      <Footer meta={meta.data} />
    </div>
  )
}

function Footer({ meta }: { meta?: Meta }) {
  return (
    <footer>
      {meta && <p>{T.footerBase(meta.base_date, meta.confirmed_month)}</p>}
      <p>{T.footerNotAppraisal}</p>
      <p>{T.footerRange}</p>
    </footer>
  )
}

function Search() {
  const [text, setText] = useState('')
  const [items, setItems] = useState<ComplexItem[] | null>(null)
  useEffect(() => {
    if (!text.trim()) { setItems(null); return }
    const t = setTimeout(() => api.search(text).then((r) => setItems(r.items), () => setItems([])), 200)
    return () => clearTimeout(t)
  }, [text])
  return (
    <section>
      <label htmlFor="q" className="label">{T.searchLabel}</label>
      <input id="q" type="search" autoFocus value={text} placeholder={T.searchPlaceholder} onChange={(e) => setText(e.target.value)} />
      {items && items.length === 0 && <p>{T.searchEmpty}</p>}
      <ul className="list">
        {items?.map((c) => (
          <li key={c.complex_id}>
            <a href={`#/c/${c.complex_id}`}>
              <strong>{c.name}</strong>
              <span className="muted"> {c.gu} {c.dong}{c.households ? ` · ${c.households.toLocaleString()}${T.households}` : ''}{c.built_year ? ` · ${c.built_year}${T.built}` : ''}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}

function ComplexPage({ id, area }: { id: string; area?: number }) {
  const profile = useLoad(() => api.profile(id), [id])
  if (!profile.data) return <Status error={profile.error} reload={profile.reload} />
  const p = profile.data
  const a = area && p.areas.includes(area) ? area : p.default_area ?? undefined
  return (
    <>
      <a href="#/" className="back">{T.back}</a>
      <ProfileCard p={p} />
      {a !== undefined && (
        <section>
          <label htmlFor="area" className="label">{T.area}</label>
          <select id="area" value={a} onChange={(e) => go(`#/c/${id}?area=${e.target.value}`)}>
            {p.areas.map((x) => <option key={x} value={x}>{x}㎡ (약 {Math.round(x / 3.3058)}평)</option>)}
          </select>
          <FloorRanges id={id} area={a} />
          <TradesList id={id} area={a} />
          <a className="primary" href={`#/c/${id}/judge?area=${a}`}>{T.judgeButton}</a>
        </section>
      )}
      <FlowCard gu={p.complex.gu} />
      <SimilarCard p={p} />
    </>
  )
}

function ProfileCard({ p }: { p: Profile }) {
  const c = p.complex
  return (
    <section>
      <h1>{c.name}</h1>
      <p className="muted">{c.address_road ?? ''}{c.address_road && c.address_jibun ? ' · ' : ''}{c.address_jibun ? `${c.gu} ${c.address_jibun}` : c.gu}</p>
      <p>
        {c.households ? `${c.households.toLocaleString()}${T.households}` : ''}
        {c.built_year ? ` · ${c.built_year}${T.built}` : ''}
        {c.top_floor ? ` · 최고 ${c.top_floor}${T.floorUnit}` : ''}
      </p>
      {c.tags && <ul className="tags">{c.tags.split(' · ').map((t) => <li key={t}>{t}</li>)}{c.rebuild_stage && <li>{c.rebuild_stage}</li>}</ul>}
      <p className="muted">
        {c.station_exit_m != null && `${T.stationExit} ${Math.round(c.station_exit_m)}m`}
        {c.elementary_school && ` · ${T.elementary} ${c.elementary_school} ${Math.round(c.elementary_m ?? 0)}m`}
      </p>
    </section>
  )
}

function groups(rows: FloorRow[]): { name: string; rows: FloorRow[] }[] {
  // 6-5 제안 그대로: 저층 1~3층 · 고층 = 최고층부터 아래로 ⌈최고층 ÷ 3⌉개 층 · 나머지 중층 (묶음 방식은 사용성 테스트에서 확정)
  const top = rows[rows.length - 1]?.floor ?? 0
  const highFrom = Math.max(4, top - Math.ceil(top / 3) + 1)
  return [
    { name: T.low, rows: rows.filter((r) => r.floor <= 3) },
    { name: T.mid, rows: rows.filter((r) => r.floor > 3 && r.floor < highFrom) },
    { name: T.high, rows: rows.filter((r) => r.floor >= highFrom) },
  ].filter((g) => g.rows.length)
}

function FloorRanges({ id, area }: { id: string; area: number }) {
  const fp = useLoad(() => api.fairPrice(id, area), [id, area])
  const [all, setAll] = useState(false)
  if (!fp.data) return <Status error={fp.error} reload={fp.reload} />
  const rows = fp.data.floors
  const reason = rows.find((r) => !r.judgeable)?.reference_reason
  return (
    <div className="card">
      <h2>{T.floorGroups}</h2>
      {reason && <p className="note"><span className="tag-ref">{T.referenceTag}</span> {reason}</p>}
      <table>
        <thead><tr><th scope="col">{T.floor}</th><th scope="col">{T.range}</th><th scope="col">{T.fair}</th></tr></thead>
        <tbody>
          {all
            ? rows.map((r) => <tr key={r.floor}><th scope="row">{r.floor}{T.floorUnit}</th><td>{won(r.range_low)} ~ {won(r.range_high)}</td><td className="muted">{won(r.fair_price)}</td></tr>)
            : groups(rows).map((g) => {
              const lo = Math.min(...g.rows.map((r) => r.range_low)), hi = Math.max(...g.rows.map((r) => r.range_high))
              const f0 = g.rows[0], f1 = g.rows[g.rows.length - 1]
              return (
                <tr key={g.name}>
                  <th scope="row">{g.name} <span className="muted">({f0.floor}{f0 === f1 ? '' : `~${f1.floor}`}{T.floorUnit})</span></th>
                  <td>{won(lo)} ~ {won(hi)}</td>
                  <td className="muted">{f0 === f1 ? won(f0.fair_price) : `${won(Math.min(...g.rows.map((r) => r.fair_price)))} ~ ${won(Math.max(...g.rows.map((r) => r.fair_price)))}`}</td>
                </tr>
              )
            })}
        </tbody>
      </table>
      <button className="link" onClick={() => setAll(!all)} aria-expanded={all}>{all ? T.floorFold : T.floorAll}</button>
    </div>
  )
}

function TradesList({ id, area }: { id: string; area: number }) {
  const tr = useLoad(() => api.trades(id, area), [id, area])
  if (!tr.data) return <Status error={tr.error} reload={tr.reload} />
  return <TradesView t={tr.data} />
}

function TradesView({ t }: { t: Trades }) {
  return (
    <div className="card">
      <h2>{T.tradesTitle}</h2>
      {t.trades.length === 0 ? <p>{T.tradesNone}</p> : (
        <ul className="list">
          {t.trades.map((x, i) => (
            <li key={i}>
              {x.contract_date} · {x.floor}{T.floorUnit}{x.building ? ` · ${/^\d+$/.test(x.building) ? `${x.building}동` : x.building}` : ''} · <strong>{won(x.price)}</strong>
              {x.trade_type === '직거래' && <span className="muted"> · {T.direct}</span>}
              {x.after_base_date && <span className="muted"> · {T.afterBase}</span>}
            </li>
          ))}
        </ul>
      )}
      {t.cancelled_count > 0 && <p className="muted">{T.cancelled(t.cancelled_count)}</p>}
    </div>
  )
}

function FlowCard({ gu }: { gu: string }) {
  const f = useLoad(() => api.flow(gu), [gu])
  const [open, setOpen] = useState(false)
  if (!f.data) return <Status error={f.error} reload={f.reload} />
  const d: Flow = f.data
  const w = d.weeks[0]
  const pct = (v: number | null) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`)
  return (
    <section className="card">
      <h2>{T.flowTitle(gu)}</h2>
      {w && (
        <>
          <p><strong>{T.flowRank(w.rank_4w)}</strong>{w.top_rising && <span className="tag-ref"> {T.flowTop}</span>} <span className="muted">({w.published} 공표)</span></p>
          <p>{T.sale4w} {pct(w.sale_4w_pct)} · {T.jeonse4w} {pct(w.jeonse_4w_pct)}</p>
          <p className="muted">{T.supplyDemand(w.region, w.sale_supply_demand)}</p>
        </>
      )}
      <h3>{T.policyTitle}</h3>
      {d.policy_events.length === 0 ? <p className="muted">{T.policyNone}</p> : (
        <button className="link" onClick={() => setOpen(!open)} aria-expanded={open}>{T.policyToggle(d.policy_events.length, open)}</button>
      )}
      {open && (
        <ul className="list">
          {d.policy_events.map((e) => (
            <li key={e.event_id}>
              <span className="muted">{e.announce_date ?? e.effective_date}{e.effective_date && e.effective_date > d.base_date ? ` · ${e.effective_date} 시행 예정` : ''}</span> {e.source_url ? <a href={e.source_url} target="_blank" rel="noreferrer">{e.name}</a> : e.name}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function SimilarCard({ p }: { p: Profile }) {
  const [scope, setScope] = useState<'same_gu' | 'seoul'>('same_gu')
  const items = p.similar[scope]
  return (
    <section className="card">
      <h2>{T.similarTitle}</h2>
      <p className="muted">{T.similarNote}</p>
      <div role="tablist" className="tabs">
        {(['same_gu', 'seoul'] as const).map((s) => (
          <button key={s} role="tab" aria-selected={scope === s} onClick={() => setScope(s)}>{s === 'same_gu' ? T.similarSameGu : T.similarSeoul}</button>
        ))}
      </div>
      <ul className="list">
        {items.map((c) => (
          <li key={c.complex_id}>
            <a href={`#/c/${c.complex_id}`}><strong>{c.name}</strong></a>
            <span className="muted"> {c.gu} {c.dong}{c.households ? ` · ${c.households.toLocaleString()}${T.households}` : ''}{c.built_year ? ` · ${c.built_year}${T.built}` : ''}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function JudgePage({ id, area, floor }: { id: string; area?: number; floor?: number }) {
  const profile = useLoad(() => api.profile(id), [id])
  const a = area ?? profile.data?.default_area ?? undefined
  const fp = useLoad(() => (a ? api.fairPrice(id, a) : Promise.reject()), [id, a])
  const [fl, setFl] = useState<number | undefined>(floor)
  const [text, setText] = useState('')
  const [result, setResult] = useState<{ key: string; r: Judgment } | null>(null)
  const [failed, setFailed] = useState(false)
  const asking = useMemo(() => parseAsking(text), [text])
  const floors = fp.data?.floors ?? []
  // 층은 기본값 없이 고르게 한다: 1층과 가운데 층의 적정가 차이가 범위 반폭보다 큰 면적이 58.5% (2026-12-02 실측) — 고르지 않은 기본 층으로 판정하면 결과가 바뀐다
  const f = fl
  const key = `${a}|${f}|${asking}`   // 입력이 바뀌면 옛 판정 카드를 보이지 않게
  if (!profile.data) return <Status error={profile.error} reload={profile.reload} />
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!asking || !a || !f) return
    setFailed(false)
    api.judge({ complex_id: id, area: a, floor: f, asking_price: asking }).then((r) => setResult({ key, r }), () => setFailed(true))
  }
  return (
    <>
      <a href={`#/c/${id}${a ? `?area=${a}` : ''}`} className="back">{T.backToComplex}</a>
      <section>
        <h1>{T.judgeTitle}</h1>
        <p className="muted">{profile.data.complex.name} · {profile.data.complex.gu}</p>
        <form onSubmit={submit} className="form">
          <label htmlFor="j-area" className="label">{T.area}</label>
          <select id="j-area" value={a} onChange={(e) => go(`#/c/${id}/judge?area=${e.target.value}`)}>
            {profile.data.areas.map((x) => <option key={x} value={x}>{x}㎡</option>)}
          </select>
          <label htmlFor="j-floor" className="label">{T.floor}</label>
          <select id="j-floor" value={f ?? ''} onChange={(e) => setFl(Number(e.target.value))} disabled={!floors.length} required>
            <option value="" disabled>{T.floorChoose}</option>
            {floors.map((r) => <option key={r.floor} value={r.floor}>{r.floor}{T.floorUnit}</option>)}
          </select>
          <label htmlFor="j-ask" className="label">{T.asking}</label>
          <input id="j-ask" inputMode="text" value={text} placeholder={T.askingPlaceholder} onChange={(e) => setText(e.target.value)} aria-describedby="j-ask-help" />
          <p id="j-ask-help" className={text && !asking ? 'warn' : 'muted'}>
            {text ? (asking ? T.askingPreview(`${won(asking)}원`) : T.askingInvalid) : T.askingNotice}
          </p>
          <button type="submit" className="primary" disabled={!asking || !f}>{T.judge}</button>
        </form>
        {failed && <p role="alert">{T.error}</p>}
      </section>
      {result?.key === key && <JudgmentCard r={result.r} />}
      {a && <TradesList id={id} area={a} />}
    </>
  )
}

function JudgmentCard({ r }: { r: Judgment }) {
  const j = JUDGMENT[r.judgment]
  // 막대 위치는 API가 판정 규칙 눈금으로 준다 (양 끝 = '다소'와 한 단계 위의 경계). 색만으로 구분하지 않음 — 위치 · 문구 · 숫자 (6-8)
  const { range_start: rs, range_end: re, mark } = r.bar
  return (
    <section className="card judgment" aria-live="polite">
      <p className="muted">{T.askingPreview(`${won(r.asking_price)}원`)}</p>
      <h2>{j.label}</h2>
      <p>{r.judgment === 'reference' ? r.reference_reason : j.sub}</p>
      <div className="bar" role="img" aria-label={`80% 범위 ${won(r.range_low)} ~ ${won(r.range_high)}, 호가 ${won(r.asking_price)}`}>
        <div className="bar-range" style={{ left: `${rs * 100}%`, width: `${(re - rs) * 100}%` }} />
        <div className="bar-mark" style={{ left: `${mark * 100}%` }}><span>호가</span></div>
      </div>
      <div className="bar-labels" style={{ marginLeft: `calc(${rs * 100}% - 2.5em)`, width: `calc(${(re - rs) * 100}% + 5em)` }}>
        <span>{won(r.range_low)}</span><span>{won(r.range_high)}</span>
      </div>
      <p><strong>{T.diff(r.diff_pct)}</strong> <span className="muted">({T.fair} {won(r.fair_price)})</span></p>
      {r.explain && (
        <div className="explain">
          <h3>{T.explainTitle}</h3>
          <ol>
            <li>{T.step1(r.explain.last_contract_date, r.explain.last_floor, won(r.explain.last_price))}</li>
            <li>{T.step2(r.explain.index_change_pct, won(r.explain.adjusted_price))}</li>
            <li>{T.step3(r.explain.model_adjust_pct)}</li>
            <li>{T.step4(won(r.fair_price), won(r.range_low), won(r.range_high))}</li>
          </ol>
        </div>
      )}
    </section>
  )
}
