// 검색 한 칸: 단지 · 지역(구 · 동) · 학교 (설계 4-2). 자동완성 최대 10건, 종류별 묶음, 위아래 · Enter · Esc
import { useEffect, useId, useState } from 'react'
import { api, type SearchResult } from './api.ts'
import { T } from './copy.ts'
import { go } from './load.tsx'
import { href, type HouseType, type Route } from './route.ts'

type Hit = { key: string; group: string; label: string; sub: string; route: Route }

// 최대 10건: 지역 · 학교는 3건까지 먼저 자리를 잡고 나머지를 단지로 ("송파"에 단지 10곳이 차서 송파구가 안 보이던 문제, 브라우저 테스트 2026-12-06)
function hits(r: SearchResult, type?: 'officetel'): Hit[] {
  const regions = r.regions.slice(0, 3).map((g) => ({ key: `r${g.gu}${g.dong ?? ''}`, group: T.groupRegion, label: g.dong ? `${g.gu} ${g.dong}` : g.gu, sub: '',
    route: { kind: 'region', gu: g.gu, dong: g.dong ?? undefined, ...(type ? { type } : {}) } as Route }))
  const schools = r.schools.slice(0, 3).map((s) => ({ key: `s${s.name}`, group: T.groupSchool, label: s.name, sub: '', route: { kind: 'school', name: s.name } as Route }))
  const kindOf = (c: SearchResult['items'][number]): HouseType => c.kind ?? 'apartment'
  const items = [...r.items].sort((x, y) => Number(kindOf(x) === 'officetel') - Number(kindOf(y) === 'officetel'))   // 아파트 묶음 뒤에 오피스텔 묶음
  const complexes = items.slice(0, 10 - regions.length - schools.length).map((c) => ({ key: `c${c.complex_id}`, group: T.kinds[kindOf(c)], label: c.name,
    sub: [`${c.gu} ${c.dong}`, c.households ? `${c.households.toLocaleString()}${T.unit[kindOf(c)]}` : '', c.built_year ? `${c.built_year}${T.built}` : ''].filter(Boolean).join(' · '),
    route: { kind: 'complex', id: c.complex_id, area: undefined, floor: undefined } as Route }))
  return [...regions, ...complexes, ...schools]
}

export default function SearchBox({ autoFocus, initial = '', compact, type }: { autoFocus?: boolean; initial?: string; compact?: boolean; type?: 'officetel' }) {
  const [text, setText] = useState(initial)
  const [typed, setTyped] = useState(false)   // 미리 채운 말(지역 이름 등)로는 자동완성을 열지 않는다 — 고친 뒤에만
  const [list, setList] = useState<Hit[] | null>(null)
  const [active, setActive] = useState(0)
  const id = useId()
  useEffect(() => { setText(initial); setTyped(initial !== '' && !compact) }, [initial, compact])
  useEffect(() => {
    if (!typed || !text.trim()) { setList(null); return }
    const t = setTimeout(() => api.search(text).then((r) => { setList(hits(r, type)); setActive(0) }, () => setList([])), 180)
    return () => clearTimeout(t)
  }, [text, typed, type])
  const pick = (h: Hit) => { setList(null); go(href(h.route)) }
  const onKey = (e: React.KeyboardEvent) => {
    if (!list?.length) return
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((active + 1) % list.length) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((active - 1 + list.length) % list.length) }
    else if (e.key === 'Enter') { e.preventDefault(); pick(list[active]) }
    else if (e.key === 'Escape') setList(null)
  }
  return (
    <div className={compact ? 'search compact' : 'search'}>
      <label htmlFor={id} className="sr-only">{T.homeSearch}</label>
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" strokeWidth="2.4" /><path d="M16.5 16.5L21 21" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" /></svg>
      <input id={id} type="search" role="combobox" aria-expanded={!!list?.length} aria-controls={`${id}-list`} aria-autocomplete="list"
        aria-activedescendant={list?.length ? `${id}-${active}` : undefined} autoFocus={autoFocus} value={text} placeholder={T.homeSearch}
        onChange={(e) => { setText(e.target.value); setTyped(true) }} onKeyDown={onKey} />
      {list && (
        <ul id={`${id}-list`} role="listbox" className="suggest">
          {list.length === 0 && <li className="muted none">{T.searchNone}</li>}
          {list.map((h, i) => (
            <li key={h.key} id={`${id}-${i}`} role="option" aria-selected={i === active} className={i === active ? 'on' : ''}
              onMouseDown={(e) => { e.preventDefault(); pick(h) }} onMouseEnter={() => setActive(i)}>
              {(i === 0 || list[i - 1].group !== h.group) && <span className="group">{h.group}</span>}
              <strong>{h.label}</strong>{h.sub && <span className="muted"> {h.sub}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
