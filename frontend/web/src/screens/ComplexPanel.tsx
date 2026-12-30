// 단지 패널 (설계 4-5): 지금의 단지 화면 + 판정 화면을 지도 위 패널 하나로. 도면 스타일은 여기 층별 그림 · 호가 표시에만.
// 숫자는 API 그대로 (6-1) — 평형 요약 = fair-price total · value (지도 · 목록과 같은 열), 층 묶음 최저 · 최고만 화면이 묶는다.
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, type FairPrice, type FloorRow, type Flow, type Judgment, type Profile, type Trades } from '../api.ts'
import { JUDGMENT, T } from '../copy.ts'
import { area as areaText, parseAsking, won } from '../format.ts'
import { href, placed, type Area, type HouseType } from '../route.ts'
import { Footer } from '../Footer.tsx'
import { linkTo, Status, swap, useLoad } from '../load.tsx'
import Sheet from '../Sheet.tsx'
import AiPanel from './AiPanel.tsx'

// 면적이 이보다 많으면 단추 대신 목록 상자 — 넓은 화면에서 단추가 두 줄을 넘으면 가격이 밀린다.
// 7개 이상: 아파트 221곳 · 오피스텔 153곳 (2026-12 판). 옆으로 넘기는 줄은 불편해서 쓰지 않는다 (사용자 2026-12-22)
const MANY_AREAS = 6

type Props = { id: string; area?: number; floor?: number; onClose: () => void; onHome?: (k: HouseType, a: Area) => void }

export default function ComplexPanel({ id, area, floor, onClose, onHome }: Props) {
  const profile = useLoad(() => api.profile(id), [id])
  const p = profile.data
  const apt = (p?.complex.kind ?? 'apartment') === 'apartment'   // 오피스텔: 시세 흐름 · 배정 초등학교 · AI는 아파트 자료라 뺀다
  const at = p?.complex.area ?? 'seoul'
  useEffect(() => {
    if (p) onHome?.(p.complex.kind ?? 'apartment', p.complex.area ?? 'seoul')
    else if (profile.error) onHome?.('apartment', 'seoul')   // 없는 단지여도 뒤의 지도는 뜨게
  }, [p, profile.error, onHome])
  const a = p ? (area && p.areas.includes(area) ? area : p.default_area ?? undefined) : undefined
  const [bar, setBar] = useState<HTMLElement | null>(null)   // 아래 고정 막대 — 버튼은 평형 · 층 · 가격을 아는 AreaDetail이 채운다
  return (
    <Sheet className="panel-right" label={p?.complex.name ?? T.loading} onClose={onClose} foot={<div className="panel-foot" ref={setBar} />}>
      {!p ? <Status error={profile.error} reload={profile.reload} /> : (
        <>
          <ProfileHead p={p} />
          {/* 배정 초등학교는 가격 아래 (사용자 2026-12-16): 휴대폰에서 예상 거래가가 먼저 보이게 */}
          {a !== undefined ? <AreaBody id={id} p={p} area={a} floor={floor} bar={bar} /> : apt && <SchoolCard c={p.complex} />}
          {apt && <FlowCard gu={p.complex.gu} area={at} />}
          <SimilarCard p={p} area={at} />
        </>
      )}
      <Footer />
    </Sheet>
  )
}

function ProfileHead({ p }: { p: Profile }) {
  const c = p.complex
  const h = useRef<HTMLHeadingElement>(null)
  useEffect(() => { h.current?.focus() }, [c.complex_id])   // 패널이 열리면 초점을 제목으로 (키보드 · 화면 낭독기)
  return (
    <header className="cx-head">
      <h1 ref={h} tabIndex={-1}>{c.name}</h1>
      <p className="muted">{c.address_road ?? ''}{c.address_road && c.address_jibun ? ' · ' : ''}{c.area && c.area !== 'seoul' ? `${T.areas[c.area]} ` : ''}{c.address_jibun ? `${c.gu} ${c.address_jibun}` : c.gu}</p>
      <p className="muted">
        {/* API가 준 칸만 보여 준다 (다른 주택 유형 대비, 설계 4-8) */}
        {[c.households ? `${c.households.toLocaleString()}${T.unit[c.kind ?? 'apartment']}` : '', c.built_year ? `${c.built_year}${T.built}` : '',
          c.parking_per_household != null ? T.parking(c.parking_per_household) : '',
          c.top_floor ? `최고 ${c.top_floor}${T.floorUnit}` : '', c.station_exit_m != null ? `${T.stationExit} ${Math.round(c.station_exit_m)}m` : '']
          .filter(Boolean).join(' · ')}
      </p>
      {/* 경기 · 인천은 규칙 태그가 없다 → 재건축 단계만이라도, 무엇의 단계인지 붙여서 */}
      {(c.tags || c.rebuild_stage) && <ul className="tags">{(c.tags ? c.tags.split(' · ') : []).map((t) => <li key={t}>{t}</li>)}{c.rebuild_stage && <li>{c.tags ? '' : `${T.rebuild} `}{c.rebuild_stage}</li>}</ul>}
    </header>
  )
}

// 배정 초등학교 카드: 학구도 배정 학교를 먼저, 가장 가까운 학교가 배정 학교가 아니면 그것도 밝힌다 (2026-12-04). 이름을 누르면 그 학교 배정 단지
function SchoolCard({ c }: { c: Profile['complex'] }) {
  const to = (name: string) => href({ kind: 'school', name, ...placed(c.area) })
  return (
    <div className="school-card" id="cx-school">
      <span className="school-title">{T.schoolTitle}</span>
      {c.assigned_school && c.school_zone_date ? (
        <>
          <p className="school-name">
            {c.assigned_school.split(' · ').map((s, i) => (
              <span key={s}>{i > 0 && ' · '}{!c.linked_schools || c.linked_schools.includes(s) ? <a href={to(s)} onClick={linkTo(to(s))}>{s}</a> : s}</span>
            ))}
            {c.assigned_school_m != null && <span className="muted"> · {Math.round(c.assigned_school_m)}m</span>}
          </p>
          <p className="muted small">{T.schoolNote(c.school_zone_date)}</p>
        </>
      ) : <p className="muted small">{T.noZone}</p>}
      {c.elementary_school && c.elementary_m != null && !(c.assigned_school ?? '').split(' · ').includes(c.elementary_school) &&
        <p className="muted small">{T.nearestNotAssigned(c.elementary_school, c.elementary_m)}</p>}
    </div>
  )
}

function AreaBody({ id, p, area, floor, bar }: { id: string; p: Profile; area: number; floor?: number; bar: HTMLElement | null }) {
  const fp = useLoad(() => api.fairPrice(id, area), [id, area])
  const setArea = (x: number) => swap(href({ kind: 'complex', id, area: x, floor: undefined }))   // 기록을 늘리지 않음 — 닫기 한 번에 닫히게
  return (
    <>
      {p.areas.length > MANY_AREAS ? (
        <label className="area-pick">
          <span>{T.area}</span>
          <select value={area} onChange={(e) => setArea(Number(e.target.value))}>
            {p.areas.map((x) => <option key={x} value={x}>{areaText(x, p.supply[x])}</option>)}
          </select>
        </label>
      ) : (
        <div className="chips areas" role="group" aria-label={T.area}>
          {p.areas.map((x) => <button key={x} className={x === area ? 'chip on' : 'chip'} aria-pressed={x === area} onClick={() => setArea(x)}>{areaText(x, p.supply[x])}</button>)}
        </div>
      )}
      {!fp.data ? <><Status error={fp.error} reload={fp.reload} />{p.complex.kind !== 'officetel' && <SchoolCard c={p.complex} />}</> : <AreaDetail id={id} c={p.complex} supply={p.supply[fp.data.area_m2]} f={fp.data} floor={floor} bar={bar} />}
    </>
  )
}

function AreaDetail({ id, c, supply, f, floor, bar }: { id: string; c: Profile['complex']; supply?: number; f: FairPrice; floor?: number; bar: HTMLElement | null }) {
  const [fl, setFl] = useState<number | undefined>(floor && f.floors.some((r) => r.floor === floor) ? floor : undefined)
  const [asking, setAsking] = useState<number | undefined>()   // 비교 결과가 보이는 호가만 AI에 넘긴다 (입력을 바꾸면 빠짐)
  const [ai, setAi] = useState(false)
  const aiButton = useRef<HTMLButtonElement>(null)
  const reason = f.floors.find((r) => !r.judgeable)?.reference_reason
  const apt = c.kind !== 'officetel'
  const closeAi = (target?: string) => {
    setAi(false)
    // 근거 칩을 누르면 단지 패널의 그 칸으로, 그냥 닫으면 AI 버튼으로 초점을 돌려준다
    requestAnimationFrame(() => {
      const el = target ? document.getElementById(`cx-${target}`) : null
      if (el) { el.scrollIntoView({ block: 'start' }); el.focus({ preventScroll: true }) } else aiButton.current?.focus()
    })
  }
  // 휴대폰의 뒤로 가기가 단지까지 닫지 않게, AI 창을 열 때 기록을 하나 쌓고 닫을 때 되돌린다
  const goTo = useRef<string | undefined>(undefined)
  const openAi = () => { window.history.pushState({ ...window.history.state, ai: true }, ''); setAi(true) }
  const leaveAi = (target?: string) => { goTo.current = target; window.history.back() }
  useEffect(() => {
    if (!ai) return
    const back = () => { closeAi(goTo.current); goTo.current = undefined }
    window.addEventListener('popstate', back)
    return () => window.removeEventListener('popstate', back)
  }, [ai])
  return (
    <>
      <div className="summary" id="cx-fair" tabIndex={-1}>
        <p className="muted">{T.fairOf(f.area_m2, supply)}</p>
        <p className="big">{won(f.total)}</p>
        <p>{T.perPyeongAbout(won(f.value))}{reason && <span className="tag-ref"> {T.referenceTag}</span>}</p>
      </div>
      {reason && <p className="note">{reason}</p>}
      <FloorDrawing rows={f.floors} selected={fl} />
      {apt && <SchoolCard c={c} />}
      <JudgeForm id={id} gu={c.gu} area={f.area_m2} floors={f.floors} floor={fl} setFloor={setFl} onJudged={setAsking} />
      <TradesList id={id} area={f.area_m2} title={apt ? T.tradesTitle : T.tradesTitleO} />
      {bar && createPortal(
        <>
          <button className="secondary" onClick={() => document.getElementById('cx-judge')?.scrollIntoView({ block: 'start' })}>{T.judgeOpen}</button>
          {apt && <button ref={aiButton} className="primary" onClick={openAi}>{T.aiOpen}</button>}
        </>, bar)}
      {/* 화면 전체 기준으로 놓는다: 단지 패널 안에 두면 그 스크롤에 밀려 잘린다 (2026-12-16) */}
      {ai && createPortal(<AiPanel id={id} name={c.name} at={c.area ?? 'seoul'} area={f.area_m2} floor={fl} asking={asking} onClose={leaveAi} />, document.querySelector('.app')!)}
    </>
  )
}

// 6-5 그대로: 저층 1~3층 · 고층 = 최고층부터 아래로 ⌈최고층 ÷ 3⌉개 층 · 나머지 중층 (묶음 방식은 사용성 테스트에서 확정)
export function groups(rows: FloorRow[]): { name: string; rows: FloorRow[] }[] {
  const top = rows[rows.length - 1]?.floor ?? 0
  const highFrom = Math.max(4, top - Math.ceil(top / 3) + 1)
  return [
    { name: T.high, rows: rows.filter((r) => r.floor >= highFrom) },
    { name: T.mid, rows: rows.filter((r) => r.floor > 3 && r.floor < highFrom) },
    { name: T.low, rows: rows.filter((r) => r.floor <= 3) },
  ].filter((g) => g.rows.length)
}

// 도면: 층 단면(위 = 고층) · 치수선(예상 가격대) · 모눈 바탕. 고른 층이 속한 줄은 색 + 굵기 + 글자 "이 집"
function FloorDrawing({ rows, selected }: { rows: FloorRow[]; selected?: number }) {
  const [all, setAll] = useState(false)
  const lines = all
    ? [...rows].reverse().map((r) => ({ key: `${r.floor}`, label: `${r.floor}${T.floorUnit}`, lo: r.range_low, hi: r.range_high, mid: r.fair_price, on: r.floor === selected }))
    : groups(rows).map((g) => {
      const f0 = g.rows[0], f1 = g.rows[g.rows.length - 1]
      return { key: g.name, label: `${g.name} ${f0.floor}${f0 === f1 ? '' : `~${f1.floor}`}${T.floorUnit}`,
        lo: Math.min(...g.rows.map((r) => r.range_low)), hi: Math.max(...g.rows.map((r) => r.range_high)),
        mid: g.rows[Math.floor(g.rows.length / 2)].fair_price, on: g.rows.some((r) => r.floor === selected) }
    })
  const min = Math.min(...lines.map((l) => l.lo)), max = Math.max(...lines.map((l) => l.hi))
  const x = (v: number) => (max === min ? 50 : ((v - min) / (max - min)) * 100)
  return (
    <figure className="drawing">
      <figcaption>{T.floorGroups}</figcaption>
      {lines.map((l) => (
        <div key={l.key} className={l.on ? 'dline on' : 'dline'}>
          <span className="dlabel">{l.label}{l.on && <em> {T.thisHome}</em>}</span>
          <span className="dtrack" aria-label={`${l.label} ${T.range} ${won(l.lo)} ~ ${won(l.hi)}`} role="img">
            <i className="dim" style={{ left: `${x(l.lo)}%`, width: `${x(l.hi) - x(l.lo)}%` }} />
            <i className="tick" style={{ left: `${x(l.mid)}%` }} />
            <small style={{ left: `${x(l.lo)}%` }}>{won(l.lo)}</small>
            <small className="r" style={{ left: `${x(l.hi)}%` }}>{won(l.hi)}</small>
          </span>
        </div>
      ))}
      <button className="link" onClick={() => setAll(!all)} aria-expanded={all}>{all ? T.floorFold : T.floorAll}</button>
      <p className="muted small">{T.rangeNote}</p>
    </figure>
  )
}

type JudgeProps = { id: string; gu: string; area: number; floors: FloorRow[]; floor?: number; setFloor: (f: number) => void; onJudged: (asking?: number) => void }
function JudgeForm({ id, gu, area, floors, floor, setFloor, onJudged }: JudgeProps) {
  const [text, setText] = useState('')
  const [result, setResult] = useState<{ key: string; r: Judgment } | null>(null)
  const [failed, setFailed] = useState(false)
  const asking = useMemo(() => parseAsking(text), [text])
  // 층은 기본값 없이 고르게 한다: 1층과 가운데 층의 예상 거래가 차이가 범위 반폭보다 큰 면적이 58.5% (2026-12-02 실측)
  const key = `${area}|${floor}|${asking}`   // 입력이 바뀌면 옛 결과 카드를 숨긴다
  const shown = result?.key === key ? result.r.asking_price : undefined
  useEffect(() => { onJudged(shown) }, [shown, onJudged])
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!asking || !floor) return
    setFailed(false)
    api.judge({ complex_id: id, area, floor, asking_price: asking }).then((r) => setResult({ key, r }), () => setFailed(true))
  }
  return (
    <section className="judge" id="cx-judge">
      <h2>{T.judgeTitle}</h2>
      <form onSubmit={submit} className="form">
        <label htmlFor="j-floor" className="label">{T.floor}</label>
        <select id="j-floor" value={floor ?? ''} onChange={(e) => setFloor(Number(e.target.value))} required>
          <option value="" disabled>{T.floorChoose}</option>
          {floors.map((r) => <option key={r.floor} value={r.floor}>{r.floor}{T.floorUnit}</option>)}
        </select>
        <label htmlFor="j-ask" className="label">{T.asking}</label>
        <input id="j-ask" inputMode="text" value={text} placeholder={T.askingPlaceholder} onChange={(e) => setText(e.target.value)} aria-describedby="j-ask-help" />
        <p id="j-ask-help" className={text && !asking ? 'warn small' : 'muted small'}>
          {text ? (asking ? T.askingPreview(`${won(asking)}원`) : T.askingInvalid) : <>{T.askingNotice} · <a href="#/privacy">{T.privacyLink}</a></>}
        </p>
        <button type="submit" className="primary" disabled={!asking || !floor}>{T.judge}</button>
      </form>
      {failed && <p role="alert">{T.error}</p>}
      {result?.key === key && <JudgmentCard r={result.r} gu={gu} />}
    </section>
  )
}

function JudgmentCard({ r, gu }: { r: Judgment; gu: string }) {
  const j = JUDGMENT[r.judgment]
  // 막대 위치는 API가 판정 규칙 눈금으로 준다 (양 끝 = '다소'와 한 단계 위의 경계). 색만으로 구분하지 않음 — 위치 · 문구 · 숫자 (6-8)
  const { range_start: rs, range_end: re, mark } = r.bar
  return (
    <div className="result" aria-live="polite">
      <p className="muted small">{T.askingPreview(`${won(r.asking_price)}원`)}</p>
      <h3>{j.label}</h3>
      <p>{r.judgment === 'reference' ? r.reference_reason : j.sub}</p>
      <div className="bar" role="img" aria-label={T.barLabel(won(r.range_low), won(r.range_high), won(r.asking_price))}>
        <div className="bar-range" style={{ left: `${rs * 100}%`, width: `${(re - rs) * 100}%` }} />
        <div className="bar-mark" style={{ left: `${mark * 100}%` }}><span>{T.asking}</span></div>
      </div>
      <div className="bar-labels" style={{ marginLeft: `calc(${rs * 100}% - 2.5em)`, width: `calc(${(re - rs) * 100}% + 5em)` }}>
        <span>{won(r.range_low)}</span><span>{won(r.range_high)}</span>
      </div>
      <p><strong>{T.diff(r.diff_pct)}</strong> <span className="muted">({T.fair} {won(r.fair_price)})</span></p>
      {r.explain && (
        <div className="explain">
          <h4>{T.explainTitle}</h4>
          <ol>
            {[T.step1(r.explain.last_contract_date, r.explain.last_floor, won(r.explain.last_price)),
              r.explain.index_change_pct != null ? T.step2(r.explain.index_region ?? gu, r.explain.index_change_pct, won(r.explain.adjusted_price)) : null,
              r.explain.index_change_pct != null ? T.step3(r.explain.model_adjust_pct) : T.step3O(r.explain.model_adjust_pct),
              T.step4(won(r.fair_price), won(r.range_low), won(r.range_high))]
              .filter((s): s is string => s !== null).map((s, i) => <li key={i}>{'①②③④'[i]} {s}</li>)}
          </ol>
        </div>
      )}
    </div>
  )
}

function TradesList({ id, area, title }: { id: string; area: number; title: string }) {
  const tr = useLoad(() => api.trades(id, area), [id, area])
  if (!tr.data) return <Status error={tr.error} reload={tr.reload} />
  return <TradesView t={tr.data} title={title} />
}

function TradesView({ t, title }: { t: Trades; title: string }) {
  return (
    <section className="card" id="cx-trades" tabIndex={-1}>
      <h2>{title}</h2>
      {t.trades.length === 0 ? <p>{T.tradesNone}</p> : (
        <ul className="list">
          {t.trades.map((x, i) => (
            <li key={i}>
              {x.contract_date} · {x.floor}{T.floorUnit}{x.building ? ` · ${/^\d+$/.test(x.building) ? `${x.building}동` : x.building}` : ''} · <strong>{won(x.price)}</strong>
              {x.trade_type === '직거래' && <span className="muted"> · {T.direct}</span>}
              {x.after_base_date ? <span className="muted"> · {T.afterBase}</span> : x.not_in_model && <span className="muted"> · {T.notInModel}</span>}
            </li>
          ))}
        </ul>
      )}
      {t.cancelled_count > 0 && <p className="muted small">{T.cancelled(t.cancelled_count)}</p>}
      <p className="muted small">{T.tradesPending}</p>
    </section>
  )
}

function FlowCard({ gu, area }: { gu: string; area: Area }) {
  const f = useLoad(() => api.flow(gu, area), [gu, area])
  const [open, setOpen] = useState(false)
  if (!f.data) return <Status error={f.error} reload={f.reload} />
  const d: Flow = f.data
  const w = d.weeks[0]
  const pct = (v: number | null) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`)
  return (
    <section className="card" id="cx-flow" tabIndex={-1}>
      <h2>{w ? T.flowTitle(gu) : T.policyTitle}</h2>   {/* 강화 · 연천 · 가평 · 양평군은 주간 지수가 없다 */}
      {w && (
        <>
          <p><strong>{T.flowRank(w.rank_4w, w.rank_of, area)}</strong>{w.top_rising && <span className="tag-ref"> {T.flowTop(area)}</span>} <span className="muted">({T.published(w.published)})</span></p>
          <p>{T.sale4w} {pct(w.sale_4w_pct)} · {T.jeonse4w} {pct(w.jeonse_4w_pct)}</p>
          <p className="muted small">{T.supplyDemand(w.region, w.sale_supply_demand)}</p>
        </>
      )}
      {w && <h3>{T.policyTitle}</h3>}
      {d.policy_events.length === 0 ? <p className="muted">{T.policyNone}</p> : (
        <button className="link" onClick={() => setOpen(!open)} aria-expanded={open}>{T.policyToggle(d.policy_events.length, open)}</button>
      )}
      {open && (
        <ul className="list">
          {d.policy_events.map((e) => (
            <li key={e.event_id}>
              <span className="muted">{e.announce_date ?? e.effective_date}{e.effective_date && e.effective_date > d.base_date ? T.effectiveSoon(e.effective_date) : ''}</span> {e.source_url ? <a href={e.source_url} target="_blank" rel="noreferrer">{e.name}</a> : e.name}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function SimilarCard({ p, area }: { p: Profile; area: Area }) {
  const [scope, setScope] = useState<'same_gu' | 'seoul'>('same_gu')
  const items = p.similar[scope]
  const apt = p.complex.kind !== 'officetel'
  const tabs = apt && area === 'seoul'   // 경기 · 인천은 같은 시군구에서만 찾는다
  if (!tabs && items.length === 0) return null
  return (
    <section className="card" id="cx-similar" tabIndex={-1}>
      <h2>{apt ? T.similarTitle : T.similarTitleO}</h2>
      <p className="muted small">{apt ? T.similarNote : T.similarNoteO(area)}</p>
      {tabs && <div role="tablist" className="tabs">
        {(['same_gu', 'seoul'] as const).map((s) => (
          <button key={s} role="tab" aria-selected={scope === s} onClick={() => setScope(s)}>{s === 'same_gu' ? T.similarSameGu : T.similarSeoul}</button>
        ))}
      </div>}
      <ul className="list">
        {items.map((c) => (
          <li key={c.complex_id}>
            <a href={href({ kind: 'complex', id: c.complex_id, area: undefined, floor: undefined })} onClick={linkTo(href({ kind: 'complex', id: c.complex_id, area: undefined, floor: undefined }))}><strong>{c.name}</strong></a>
            <span className="muted"> {c.gu} {c.dong}{c.households ? ` · ${c.households.toLocaleString()}${T.unit[p.complex.kind ?? 'apartment']}` : ''}{c.built_year ? ` · ${c.built_year}${T.built}` : ''}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
