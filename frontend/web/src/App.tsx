// 화면 틀 (설계 docs/web-design.md 4장): 배경지도 하나 위에 위 막대 · 첫 화면 카드 · 왼쪽 목록 · 오른쪽 단지 패널.
// 화면 상태는 해시 주소로만 바뀐다 (route.ts). 좁은 화면에서는 패널이 아래 시트가 된다 (app.css)
import { useEffect, useMemo, useState } from 'react'
import { api } from './api.ts'
import { T } from './copy.ts'
import { cameInApp, go, Status, useLoad } from './load.tsx'
import MapView, { type Focus } from './map/MapView.tsx'
import { href, parse, type HouseType, type Route } from './route.ts'
import ComplexPanel from './screens/ComplexPanel.tsx'
import Home from './screens/Home.tsx'
import { Privacy, RegionPanel, SchoolPanel, useSchool } from './screens/ListPanel.tsx'
import { initialTheme, THEME_KEY, type Theme } from './theme.ts'
import './app.css'

function useRoute(): Route {
  const [r, setR] = useState(() => parse(window.location.hash))
  useEffect(() => {
    const f = () => setR(parse(window.location.hash))
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])
  return r
}

export default function App() {
  const route = useRoute()
  const [theme, setTheme] = useState<Theme>(() => initialTheme(localStorage.getItem(THEME_KEY), window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false))
  useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  const toggle = () => { const t = theme === 'dark' ? 'light' : 'dark'; localStorage.setItem(THEME_KEY, t); setTheme(t) }
  // 지도 유형: 첫 화면 · 지역은 주소대로, 건물은 그 건물의 유형, 학교는 아파트 (학구도는 아파트만)
  const [cxType, setCxType] = useState<HouseType | null>(null)
  const type: HouseType = route.kind === 'home' || route.kind === 'region' ? (route.type ?? 'apartment') : route.kind === 'complex' ? (cxType ?? 'apartment') : 'apartment'
  const map = useLoad(() => api.map(type), [type])
  const pick = (t: HouseType) => {
    const typed = t === 'officetel' ? { type: t } : {}
    go(href(route.kind === 'region' ? { kind: 'region', gu: route.gu, dong: route.dong, ...typed } : { kind: 'home', ...typed }))
  }
  const [hover, setHover] = useState<string | null>(null)
  const [moved, setMoved] = useState(false)   // 첫 화면에서 사용자가 지도를 끌면 카드를 접는다
  const [home, setHome] = useState(0)   // 로고를 누를 때마다 +1 → 지도를 서울 전체로 (이미 첫 화면이면 주소가 안 바뀌어서)
  const [lastKind, setLastKind] = useState(route.kind)
  if (route.kind !== lastKind) { setLastKind(route.kind); if (route.kind === 'home') setMoved(false) }   // 첫 화면으로 돌아오면 다시 편다
  const school = useSchool(route.kind === 'school' ? route.name : undefined)
  const sch = school.data
  const focus: Focus = useMemo(() => {
    if (route.kind === 'region') return { gu: route.gu, dong: route.dong }
    if (route.kind === 'school' && sch) return { ids: sch.complex_ids, point: { lat: sch.school.lat, lon: sch.school.lon, label: sch.school.name } }
    return null
  }, [route, sch])
  const selected = route.kind === 'complex' ? route.id : null
  const close = () => (cameInApp() ? window.history.back() : go(href({ kind: 'home' })))

  if (route.kind === 'privacy') return <Privacy />
  return (
      <div className="app">
        <header className="topbar">
          <a href="#/" className="brand" onClick={(e) => {
            e.preventDefault()
            setMoved(false); setHome(home + 1)
            if (route.kind !== 'home') go(href({ kind: 'home' }))
          }}>
            {/* 로고 (사용자 2026-12-06 '가'): 집 안에 단지 패널의 비교 막대 — 파란 막대 = 예상 가격대, 노란 점 = 내가 본 호가. public/favicon.svg와 같은 그림 */}
            <svg className="logo" aria-hidden="true" width="28" height="28" viewBox="0 0 32 32">
              <rect width="32" height="32" rx="8" className="logo-bg" />
              <path d="M16 5.5 4.5 15h3v11.5h17V15h3z" fill="#fff" />
              <rect x="9.5" y="18.2" width="13" height="3.6" rx="1.8" fill="#8db8ff" />
              <circle cx="19.5" cy="20" r="3.3" fill="#ffc533" strokeWidth="1.4" className="logo-dot" />
            </svg>
            {T.brand}
          </a>
          <div className="kinds" role="group" aria-label={T.kindToggle}>
            {(['apartment', 'officetel'] as const).map((t) => <button key={t} aria-pressed={t === type} onClick={() => t !== type && pick(t)}>{T.kinds[t]}</button>)}
          </div>
          {map.data && <span className="muted">{T.topScope(map.data.base_date, map.data.kind)}</span>}
          <button className="theme" onClick={toggle} aria-label={T.themeToggle} aria-pressed={theme === 'dark'}>{theme === 'dark' ? T.themeLight : T.themeDark}</button>
        </header>
        {route.kind === 'home' && <Home data={map.data} collapsed={moved} />}
        {map.data && route.kind === 'region' && <RegionPanel data={map.data} gu={route.gu} dong={route.dong} onHover={setHover} />}
        {map.data && route.kind === 'school' && <SchoolPanel data={map.data} name={route.name} s={school} onHover={setHover} />}
        {route.kind === 'complex' && <ComplexPanel key={route.id} id={route.id} area={route.area} floor={route.floor} onClose={close} onKind={setCxType} />}
        {map.error && <div className="map-error"><Status error reload={map.reload} /></div>}
        {/* 지도는 DOM 맨 뒤 — Tab이 말풍선 수십 개보다 검색 · 목록 · 패널에 먼저 닿게 (화면에서는 absolute로 뒤에 깔림) */}
        <MapView data={map.data} theme={theme} focus={focus} selected={selected} hovered={hover} home={home}
          onSelect={(id) => go(href({ kind: 'complex', id, area: undefined, floor: undefined }))}
          onRegion={(gu, dong) => go(href({ kind: 'region', gu, dong }))} onMoveStart={() => setMoved(true)} />

      </div>
  )
}
