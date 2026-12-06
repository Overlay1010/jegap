// 화면 틀 (설계 docs/web-design.md 4장): 배경지도 하나 위에 위 막대 · 첫 화면 카드 · 왼쪽 목록 · 오른쪽 단지 패널.
// 화면 상태는 해시 주소로만 바뀐다 (route.ts). 좁은 화면에서는 패널이 아래 시트가 된다 (app.css)
import { useEffect, useMemo, useState } from 'react'
import { api } from './api.ts'
import { T } from './copy.ts'
import { MetaContext } from './Footer.tsx'
import { cameInApp, go, Status, useLoad } from './load.tsx'
import MapView, { type Focus } from './map/MapView.tsx'
import { href, parse, type Route } from './route.ts'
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
  const map = useLoad(() => api.map(), [])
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

  if (route.kind === 'privacy') return <MetaContext.Provider value={map.data}><Privacy /></MetaContext.Provider>
  return (
    <MetaContext.Provider value={map.data}>
      <div className="app">
        <header className="topbar">
          <a href="#/" className="brand" onClick={(e) => {
            e.preventDefault()
            setMoved(false); setHome(home + 1)
            if (route.kind !== 'home') go(href({ kind: 'home' }))
          }}>{T.brand}</a>
          {map.data && <span className="muted">{T.topScope(map.data.base_date)}</span>}
          <button className="theme" onClick={toggle} aria-label={T.themeToggle} aria-pressed={theme === 'dark'}>{theme === 'dark' ? T.themeLight : T.themeDark}</button>
        </header>
        {route.kind === 'home' && <Home data={map.data} collapsed={moved} />}
        {map.data && route.kind === 'region' && <RegionPanel data={map.data} gu={route.gu} dong={route.dong} onHover={setHover} />}
        {map.data && route.kind === 'school' && <SchoolPanel data={map.data} name={route.name} s={school} onHover={setHover} />}
        {route.kind === 'complex' && <ComplexPanel key={route.id} id={route.id} area={route.area} floor={route.floor} onClose={close} />}
        {map.error && <div className="map-error"><Status error reload={map.reload} /></div>}
        {/* 지도는 DOM 맨 뒤 — Tab이 말풍선 수십 개보다 검색 · 목록 · 패널에 먼저 닿게 (화면에서는 absolute로 뒤에 깔림) */}
        <MapView data={map.data} theme={theme} focus={focus} selected={selected} hovered={hover} home={home}
          onSelect={(id) => go(href({ kind: 'complex', id, area: undefined, floor: undefined }))}
          onRegion={(gu, dong) => go(href({ kind: 'region', gu, dong }))} onMoveStart={() => setMoved(true)} />

      </div>
    </MetaContext.Provider>
  )
}
