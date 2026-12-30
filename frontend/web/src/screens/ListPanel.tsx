// 지역 · 학교 검색 화면의 왼쪽 목록 (설계 4-3 · 4-4). 값은 /api/map 그대로, 화면은 거르고 정렬만
import { useContext, useState } from 'react'
import { api, type MapComplex, type MapData, type Summary } from '../api.ts'
import { T } from '../copy.ts'
import { won } from '../format.ts'
import { sortFilter, type Band, type Sort } from '../list.ts'
import { Footer } from '../Footer.tsx'
import { go, linkTo, Status, useLoad } from '../load.tsx'
import { within } from '../map/pins.ts'
import { href, type Area } from '../route.ts'
import { Scope } from '../scope.ts'
import SearchBox from '../SearchBox.tsx'
import Sheet from '../Sheet.tsx'

type ListProps = { rows: MapComplex[]; unit: string; onHover: (id: string | null) => void }

function ComplexList({ rows, unit, onHover }: ListProps) {
  const [sort, setSort] = useState<Sort>('households')
  const [band, setBand] = useState<Band>('all')
  const shown = sortFilter(rows, sort, band)
  return (
    <>
      <div className="filters">
        <label className="sr-only" htmlFor="band">{T.bandNote}</label>
        <select id="band" value={band} onChange={(e) => setBand(e.target.value as Band)} title={T.bandNote}>
          {(Object.keys(T.band) as Band[]).map((b) => <option key={b} value={b}>{T.band[b]}{b === 'all' ? '' : ` (${T.bandNote})`}</option>)}
        </select>
        <label className="sr-only" htmlFor="sort">정렬</label>
        <select id="sort" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
          {(Object.keys(T.sort) as Sort[]).map((s) => <option key={s} value={s}>{s === 'households' ? T.sortCount(unit) : T.sort[s]}</option>)}
        </select>
      </div>
      <ul className="cx-list">
        {shown.map((c) => (
          <li key={c.id}>
            <a href={href({ kind: 'complex', id: c.id, area: undefined, floor: undefined })} onClick={linkTo(href({ kind: 'complex', id: c.id, area: undefined, floor: undefined }))} onMouseEnter={() => onHover(c.id)} onMouseLeave={() => onHover(null)}
              onFocus={() => onHover(c.id)} onBlur={() => onHover(null)}>
              <span>
                <b>{c.name}</b>
                <small>{[c.dong, c.households ? `${c.households.toLocaleString()}${unit}` : '', c.builtYear ? `${c.builtYear}년` : ''].filter(Boolean).join(' · ')}</small>
              </span>
              <span className="v">
                <small>{T.areaLabel(Math.round(c.area))}</small>
                <b>{won(c.total)}</b>
                <small>{T.perPyeong(won(c.value))}{c.judgeable ? '' : ` · ${T.pinHard}`}</small>
              </span>
            </a>
          </li>
        ))}
      </ul>
    </>
  )
}

// gu는 시 이름일 수도 있고(수원시 = 4개 구), dong은 읍 · 면 이름일 수도 있다(안중읍 = 여러 리)
export function RegionPanel({ data, summary, gu, dong, onHover }: { data: MapData; summary?: Summary; gu: string; dong?: string; onHover: (id: string | null) => void }) {
  const { area, areas } = useContext(Scope)
  const rows = data.complexes.filter((c) => within(c.gu, gu) && (!dong || within(c.dong, dong)))
  const stat = dong ? data.dong.find((d) => d.gu === gu && d.dong === dong) : data.gu.find((g) => g.gu === gu) ?? summary?.cities.find((c) => c.area === area && c.city === gu)
  const flow = data.gu.find((g) => g.gu === gu)?.sale_4w_pct
  const name = dong ? `${gu} ${dong}` : gu
  const type = data.kind === 'officetel' ? ('officetel' as const) : undefined
  return (
    <Sheet className="panel-left" label={name}>
      <SearchBox initial={name} compact type={type} />
      <div className="sum">
        <b>{T.regionCount(areas.length > 1 ? `${T.areas[area]} ${name}` : name, rows.length, data.kind)}</b>
        {stat && <span>{T.regionMedian(won(stat.value))}</span>}
        {flow != null && data.kind === 'apartment' && <span>{T.flowTitle(gu)} {flow >= 0 ? '+' : ''}{flow.toFixed(2)}%</span>}
      </div>
      {rows.length === 0 ? <p className="muted">{T.regionEmpty}</p> : <ComplexList rows={rows} unit={T.unit[data.kind]} onHover={onHover} />}
      <Footer />
    </Sheet>
  )
}

export function useSchool(name: string | undefined, area: Area) {
  return useLoad(() => (name ? api.school(name, area) : Promise.reject(new Error('no school'))), [name, area])
}

type SchoolLoad = ReturnType<typeof useSchool>

export function SchoolPanel({ data, name, s, onHover }: { data: MapData; name: string; s: SchoolLoad; onHover: (id: string | null) => void }) {
  const ids = new Set(s.data?.complex_ids ?? [])
  const rows = data.complexes.filter((c) => ids.has(c.id))
  return (
    <Sheet className="panel-left" label={name}>
      <SearchBox initial={name} compact />
      {!s.data ? <Status error={s.error} reload={s.reload} /> : (
        <>
          <div className="sum">
            <b>{T.schoolCount(name, rows.length)}</b>
            <span>{T.schoolNote(s.data.zone_date)}</span>
          </div>
          {rows.length === 0 ? <p className="muted">{T.schoolEmpty}</p> : <ComplexList rows={rows} unit={T.households} onHover={onHover} />}
        </>
      )}
      <Footer />
    </Sheet>
  )
}

export function Privacy() {
  return (
    <main className="doc">
      <a href="#/" className="back">{T.privacyBack}</a>
      <h1>{T.privacyTitle}</h1>
      <table>
        <tbody>{T.privacyRows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
      </table>
      <h2 id="ai">{T.aiTransferTitle}</h2>
      <table>
        <tbody>{T.aiTransferRows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
      </table>
      <p>{T.privacyTiles}</p>
      <p className="muted small">{T.footerNotAppraisal}</p>
      <button className="link" onClick={() => go('#/')}>{T.privacyBack}</button>
    </main>
  )
}
