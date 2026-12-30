// 화면 틀 (설계 docs/web-design.md 4장): 배경지도 하나 위에 위 막대 · 첫 화면 카드 · 왼쪽 목록 · 오른쪽 단지 패널.
// 화면 상태는 해시 주소로만 바뀐다 (route.ts). 좁은 화면에서는 패널이 아래 시트가 된다 (app.css)
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type MapData } from './api.ts'
import { T } from './copy.ts'
import { cameInApp, go, Status, swap, useLoad } from './load.tsx'
import MapView, { type Focus } from './map/MapView.tsx'
import { href, parse, placed, typedAs, type Area, type HouseType, type Route } from './route.ts'
import { Scope } from './scope.ts'
import ComplexPanel from './screens/ComplexPanel.tsx'
import Home from './screens/Home.tsx'
import { Privacy, RegionPanel, SchoolPanel, useSchool } from './screens/ListPanel.tsx'
import { initialTheme, THEME_KEY, type Theme } from './theme.ts'
import './app.css'

// 지금 화면과 지도의 유형 · 지역. 첫 화면 · 지역 · 학교는 주소가 정하고(학교는 아파트 — 학구도는 아파트만), 단지를 열면 유형은 그 건물의 것으로,
// 지역은 고르던 그대로 둔다 — 옆 지역 단지를 눌러도 색 기준이 바뀌지 않게. 단지 주소로 바로 들어왔으면 단지가 알려 줄 때까지 비어 있다
type State = { route: Route; type?: HouseType; area?: Area }
function next(s: State | undefined, route: Route): State {
  if (route.kind === 'complex' || route.kind === 'privacy') return { ...s, route }
  return { route, type: route.kind === 'school' ? 'apartment' : (route.type ?? 'apartment'), area: route.area ?? 'seoul' }
}

function useRoute() {
  const [s, setS] = useState(() => next(undefined, parse(window.location.hash)))
  useEffect(() => {
    const f = () => { const r = parse(window.location.hash); setS((old) => next(old, r)) }
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])
  const onHome = useCallback((type: HouseType, area: Area) => setS((old) => (old.route.kind === 'complex' ? { ...old, type, area: old.area ?? area } : old)), [])
  return { ...s, onHome }
}

const KINDS: HouseType[] = ['apartment', 'officetel']

export default function App() {
  const { route, type, area, onHome } = useRoute()
  const [theme, setTheme] = useState<Theme>(() => initialTheme(localStorage.getItem(THEME_KEY), window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false))
  useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  const toggle = () => { const t = theme === 'dark' ? 'light' : 'dark'; localStorage.setItem(THEME_KEY, t); setTheme(t) }
  // 공개된 지역 (유형마다). 요약을 못 받으면 서울만 — 지역을 모르는 예전 서버에서도 지금처럼 돈다
  const summaries = { apartment: useLoad(() => api.summary('apartment'), []).data, officetel: useLoad(() => api.summary('officetel'), []).data }
  const openAreas = (t: HouseType): Area[] => { const a = summaries[t]?.areas.map((x) => x.area); return a?.length ? a : ['seoul'] }
  const areas = openAreas(type ?? 'apartment')
  const areaKey = areas.join()
  const kinds = KINDS.filter((t) => t === type || !area || openAreas(t).includes(area))
  // 판이 아직 없는 지역의 주소로 들어오면 서울로 (지역 단추도 없는 오류 화면에 갇히지 않게)
  const closed = !!type && !!summaries[type] && !!area && !areas.includes(area) && route.kind !== 'complex' && route.kind !== 'privacy'
  useEffect(() => { if (closed && area !== 'seoul') swap(href({ kind: 'home', ...typedAs(type ?? 'apartment') })) }, [closed, area, type])
  const scope = useMemo(() => ({ area: area ?? 'seoul', areas: areaKey.split(',') as Area[] }), [area, areaKey])

  // 지도 자료는 받은 것을 들고 있는다: 지역을 오가거나 옆 지역을 다시 볼 때 또 받지 않게
  const cache = useRef(new Map<string, Promise<MapData>>())
  const load = useCallback((t: HouseType, a: Area) => {
    const key = `${t}|${a}`
    let p = cache.current.get(key)
    if (!p) { p = api.map(t, a); p.catch(() => cache.current.delete(key)); cache.current.set(key, p) }
    return p
  }, [])
  const map = useLoad<MapData>(() => (type && area ? load(type, area) : new Promise(() => {})), [type, area])
  const [near, setNear] = useState<{ type: HouseType; area: Area; data: MapData }[]>([])   // 화면에 걸친 옆 지역. 못 받으면 고른 지역만 보인다
  const onNeed = useCallback((need: Area[]) => {
    if (type) for (const a of need) load(type, a).then((data) => setNear((n) => (n.some((x) => x.data === data) ? n : [...n.filter((x) => x.type === type), { type, area: a, data }])), () => {})
  }, [type, load])
  // 고른 지역과 다른 지역의 단지로 들어오면(뒤로 가기 · 다시 시도) 그 지역 자료도 받아야 지도가 단지를 찾는다
  const onProfile = useCallback((t: HouseType, a: Area) => {
    onHome(t, a)
    if (t === type && area && a !== area) onNeed([a])
  }, [onHome, onNeed, type, area])
  const others = useMemo(() => near.filter((x) => x.type === type && x.area !== area).map((x) => x.data), [near, type, area])

  const pick = (t: HouseType) => go(href(route.kind === 'region' ? { kind: 'region', gu: route.gu, dong: route.dong, ...typedAs(t), ...placed(area) } : { kind: 'home', ...typedAs(t), ...placed(area) }))
  const pickArea = (a: Area) => {
    setMoved(false)
    if (a === area) setHome(home + 1)
    if (a !== area || route.kind !== 'home') go(href({ kind: 'home', ...typedAs(type && openAreas(type).includes(a) ? type : 'apartment'), ...placed(a) }))
  }
  const [hover, setHover] = useState<string | null>(null)
  const [moved, setMoved] = useState(false)   // 첫 화면에서 사용자가 지도를 끌면 카드를 접는다
  const [home, setHome] = useState(0)   // 로고를 누를 때마다 +1 → 지도를 고른 지역 전체로 (이미 첫 화면이면 주소가 안 바뀌어서)
  const [lastKind, setLastKind] = useState(route.kind)
  if (route.kind !== lastKind) { setLastKind(route.kind); if (route.kind === 'home') setMoved(false) }   // 첫 화면으로 돌아오면 다시 편다
  const school = useSchool(route.kind === 'school' ? route.name : undefined, area ?? 'seoul')
  const sch = school.data
  const focus: Focus = useMemo(() => {
    if (route.kind === 'region') return { gu: route.gu, dong: route.dong }
    if (route.kind === 'school' && sch) return { ids: sch.complex_ids, point: { lat: sch.school.lat, lon: sch.school.lon, label: sch.school.name } }
    return null
  }, [route, sch])
  const selected = route.kind === 'complex' ? route.id : null
  const close = () => (cameInApp() ? window.history.back() : go(href({ kind: 'home', ...placed(area) })))

  if (route.kind === 'privacy') return <Privacy />
  return (
    <Scope.Provider value={scope}>
      <div className="app">
        <header className="topbar">
          <a href={href({ kind: 'home', ...placed(area) })} className="brand" onClick={(e) => {
            e.preventDefault()
            setMoved(false); setHome(home + 1)
            if (route.kind !== 'home') go(href({ kind: 'home', ...placed(area) }))
          }}>
            {/* 로고 (사용자 2026-12-06 '가'): 집 안에 단지 패널의 비교 막대 — 파란 막대 = 예상 가격대, 노란 점 = 내가 본 호가. public/favicon.svg와 같은 그림 */}
            <svg className="logo" aria-hidden="true" width="28" height="28" viewBox="0 0 32 32">
              <rect width="32" height="32" rx="8" className="logo-bg" />
              <path d="M16 5.5 4.5 15h3v11.5h17V15h3z" fill="#fff" />
              <rect x="9.5" y="18.2" width="13" height="3.6" rx="1.8" fill="#8db8ff" />
              <circle cx="19.5" cy="20" r="3.3" fill="#ffc533" strokeWidth="1.4" className="logo-dot" />
            </svg>
            <span>{T.brand}</span>
          </a>
          {areas.length > 1 && (
            <div className="kinds" role="group" aria-label={T.areaToggle}>
              {areas.map((a) => <button key={a} aria-pressed={a === area} onClick={() => pickArea(a)}>{T.areas[a]}</button>)}
            </div>
          )}
          <div className="kinds" role="group" aria-label={T.kindToggle}>
            {kinds.map((t) => <button key={t} aria-pressed={t === (type ?? 'apartment')} onClick={() => t !== type && pick(t)}>{T.kinds[t]}</button>)}
          </div>
          {map.data && <span className="muted">{T.topScope(map.data.base_date, map.data.kind, area)}</span>}
          <button className="theme" onClick={toggle} aria-label={T.themeToggle} aria-pressed={theme === 'dark'}><span className="word">{theme === 'dark' ? T.themeLight : T.themeDark}</span><span className="icon" aria-hidden="true">◐</span></button>
        </header>
        {route.kind === 'home' && <Home data={map.data} area={scope.area} collapsed={moved} />}
        {map.data && route.kind === 'region' && <RegionPanel data={map.data} summary={summaries[map.data.kind]} gu={route.gu} dong={route.dong} onHover={setHover} />}
        {map.data && route.kind === 'school' && <SchoolPanel data={map.data} name={route.name} s={school} onHover={setHover} />}
        {route.kind === 'complex' && <ComplexPanel key={route.id} id={route.id} area={route.area} floor={route.floor} onClose={close} onHome={onProfile} />}
        {map.error && <div className="map-error"><Status error reload={map.reload} /></div>}
        {/* 지도는 DOM 맨 뒤 — Tab이 말풍선 수십 개보다 검색 · 목록 · 패널에 먼저 닿게 (화면에서는 absolute로 뒤에 깔림) */}
        <MapView data={map.data} near={others} summary={type && summaries[type]} area={area} areas={scope.areas} theme={theme} focus={focus} selected={selected} hovered={hover} home={home}
          onSelect={(id) => go(href({ kind: 'complex', id, area: undefined, floor: undefined }))}
          onRegion={(a, gu, dong) => go(href({ kind: 'region', gu, dong, ...typedAs(type ?? 'apartment'), ...placed(a) }))} onArea={pickArea} onNeed={onNeed} onMoveStart={() => setMoved(true)} />

      </div>
    </Scope.Provider>
  )
}
