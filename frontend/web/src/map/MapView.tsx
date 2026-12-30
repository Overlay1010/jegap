// 배경지도 + 구 · 동 경계 + 가격 말풍선 (설계 docs/web-design.md 3-2 · 4-2 ~ 4-5).
// 배경지도 = 브이월드 WMTS (밝게 Base · 어둡게 midnight). 키가 없거나 타일이 안 오면 바탕색 + 경계만 그린다 (4-6) — 말풍선 · 목록 · 검색은 그대로.
import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { MapComplex, MapData, Summary } from '../api.ts'
import { step, won, wonShort } from '../format.ts'
import type { Area } from '../route.ts'
import type { Theme } from '../theme.ts'
import { areasInView, byArea, declutter, FAR, farPins, fitHome, guPins, level, type Level, visiblePins, within } from './pins.ts'
import { T } from '../copy.ts'
import './map.css'

export type Focus = { gu?: string; dong?: string; ids?: string[]; point?: { lat: number; lon: number; label: string } } | null

type Props = {
  data: MapData | undefined   // 고른 지역
  near: MapData[]   // 화면에 걸친 옆 지역 (동 · 단지)
  summary: Summary | undefined   // 모든 지역의 시 · 군 · 구 값
  area: Area | undefined   // 고른 지역. 단지 주소로 바로 들어오면 단지가 알려 줄 때까지 비어 있다
  areas: Area[]   // 공개된 지역
  theme: Theme
  focus: Focus
  home?: number   // 바뀌면 고른 지역 전체로 (로고)
  selected: string | null
  hovered?: string | null
  onSelect: (id: string) => void
  onRegion: (area: Area, gu: string, dong?: string) => void
  onArea: (area: Area) => void
  onNeed: (areas: Area[]) => void   // 화면에 걸친 옆 지역의 자료를 받아 달라
  onMoveStart?: () => void
}

type Geo = GeoJSON.FeatureCollection<GeoJSON.Polygon | GeoJSON.MultiPolygon, Record<string, string>>

const KEY = import.meta.env.VITE_VWORLD_KEY as string | undefined
// 시군구 경계 GeoJSON의 실제 범위 (넓게 잡으면 휴대폰에서 지역이 작아져 말풍선이 더 숨음). 인천은 먼 섬(강화군 · 옹진군)을 뺀 시내
const WHOLE: Record<Area, L.LatLngBoundsLiteral> = { seoul: [[37.428, 126.764], [37.702, 127.184]], gyeonggi: [[36.894, 126.38], [38.282, 127.848]], incheon: [[37.342, 126.356], [37.639, 126.794]] }
const ISLANDS = ['강화군', '옹진군']
const MAX_PINS = 60   // 단지 말풍선 최대 수 (저사양 기기, 설계 7 성능 측정으로 조정)
const PIN_GAP = 4   // 말풍선 사이 띄움 (px)
// 패널이 가리는 쪽을 비워 두고 맞춘다: 넓은 화면 = 왼쪽 목록(380) · 오른쪽 단지 패널(400), 좁은 화면 = 아래 시트(62%)
const narrow = () => window.innerWidth < 960
const pad = (): L.FitBoundsOptions => (narrow()
  ? { paddingTopLeft: [16, 70], paddingBottomRight: [16, Math.round(window.innerHeight * 0.62)] }
  : { paddingTopLeft: [404, 80], paddingBottomRight: [24, 24] })
// 첫 화면: 휴대폰은 검색 카드가 위쪽 절반을 가린다 → 고른 지역을 카드 아래에. 옆 지역도 보이게 된 뒤로는 가운데에 두면 옆 지역만 보인다
const homePad = (): L.FitBoundsOptions => (narrow() ? { paddingTopLeft: [0, Math.round(window.innerHeight * 0.48)] } : {})
const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
const tileUrl = (theme: Theme) => `https://api.vworld.kr/req/wmts/1.0.0/${KEY}/${theme === 'dark' ? 'midnight' : 'Base'}/{z}/{y}/{x}.png`

function rings(g: GeoJSON.Polygon | GeoJSON.MultiPolygon): L.LatLngExpression[][] {
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates
  return polys.flatMap((p) => p.map((ring) => ring.map(([lon, lat]) => [lat, lon] as L.LatLngTuple)))
}

const esc = (s: string) => s.replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[ch]!)

// count = 이름 옆 작은 글자(구 · 동 아파트 수 — 이름 줄에 붙여 말풍선 높이를 그대로), note = 아래 작은 글자(단위 · 비교 어려움)
function pinHtml(cls: string, top: string, bottom: string, label: string, note = '', count = ''): L.DivIcon {
  return L.divIcon({
    className: 'pin-wrap',
    html: `<button type="button" class="pin ${cls}" aria-label="${esc(label)}"><span>${esc(top)}${count ? ` <i class="cnt">${esc(count)}</i>` : ''}</span><b>${esc(bottom)}</b>${note ? `<small>${esc(note)}</small>` : ''}</button>`,
    iconSize: undefined,
  })
}

// 우선순위 순으로 말풍선을 모두 올린 뒤 실제 크기를 재서 겹치는 뒤 것을 내린다 (글자 길이 · 단위 줄 · 휴대폰 글꼴이 달라도 맞음)
function placeApart(layer: L.LayerGroup, items: { id: string; marker: L.Marker }[], selected?: string | null, max = Infinity) {
  for (const it of items) it.marker.addTo(layer)
  const boxes = items.map((it) => {
    const r = it.marker.getElement()?.querySelector('.pin')?.getBoundingClientRect()
    return { ...it, x: r ? r.left + r.width / 2 : 0, y: r ? r.bottom : 0, w: r?.width ?? 0, h: r?.height ?? 0 }
  })
  const keep = new Set(declutter(boxes, selected, PIN_GAP).slice(0, max).map((b) => b.id))
  for (const it of items) if (!keep.has(it.id)) layer.removeLayer(it.marker)
}

// 경계 파일을 지역마다 한 번씩 받는다. 못 받은 지역은 다음에 다시
function useBoundary(what: 'gu' | 'dong', wanted: Area[]): Partial<Record<Area, Geo>> {
  const [got, setGot] = useState<Partial<Record<Area, Geo>>>({})
  const asked = useRef(new Set<Area>())
  const key = wanted.join()
  useEffect(() => {
    for (const a of key.split(',').filter(Boolean) as Area[]) {
      if (asked.current.has(a)) continue
      asked.current.add(a)
      fetch(`/boundary/${a}_${what}.geojson`).then((r) => r.json() as Promise<Geo>).then((g) => setGot((old) => ({ ...old, [a]: g })), () => asked.current.delete(a))
    }
  }, [what, key])
  return got
}

type Gu = { area: Area; line: L.Polygon; at: L.LatLng }

export default function MapView({ data, near, summary, theme, area, areas, focus, selected, hovered, home = 0, onSelect, onRegion, onArea, onNeed, onMoveStart }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const tiles = useRef<L.TileLayer | null>(null)
  const pins = useRef<L.LayerGroup | null>(null)
  const focusLayer = useRef<L.LayerGroup | null>(null)
  const [fallback, setFallback] = useState(!KEY)
  const [view, setView] = useState(0)   // 지도 이동 · 확대 때마다 말풍선 다시 그리기
  const [zoom, setZoom] = useState(11)
  const [inView, setInView] = useState<Area[]>([])   // 동 · 단지가 보일 만큼 확대했을 때 화면에 걸친 지역
  const first = useRef<Area>(area ?? 'seoul')
  const cb = useRef({ onSelect, onRegion, onArea, onNeed, onMoveStart })
  useEffect(() => { cb.current = { onSelect, onRegion, onArea, onNeed, onMoveStart } }, [onSelect, onRegion, onArea, onNeed, onMoveStart])

  // 지도 한 번
  useEffect(() => {
    const m = L.map(box.current!, { zoomControl: false, attributionControl: true, minZoom: 8, maxZoom: 18, zoomSnap: 0.25 })   // 0.25: 휴대폰에서 서울이 폭에 꼭 맞게 (0.5면 한 단계 작게 잡혀 구 말풍선이 더 숨음). 8: 휴대폰에서 경기 전체
    L.control.zoom({ position: 'bottomleft' }).addTo(m)
    m.attributionControl.setPrefix(false).addAttribution(T.mapAttribution)
    m.on('moveend zoomend', () => { setView((v) => v + 1); setZoom(m.getZoom()) })
    m.fitBounds(WHOLE[first.current], homePad())   // 처음부터 고른 지역에서 시작한다
    m.on('dragstart', () => cb.current.onMoveStart?.())   // 사용자가 끌 때만 (코드가 부르는 fitBounds의 zoomstart는 빼고)
    pins.current = L.layerGroup().addTo(m)
    focusLayer.current = L.layerGroup().addTo(m)
    map.current = m
    return () => { m.remove(); map.current = null }
  }, [])

  // 고른 지역의 시군구 경계를 먼저, 다른 지역은 요약이 온 뒤에. 동 경계는 크기가 커서 그 지역을 가까이 볼 때만
  const guGeo = useBoundary('gu', [...(area ? [area] : []), ...areas])
  const dongGeo = useBoundary('dong', [...(area && focus?.gu ? [area] : []), ...inView])

  // 배경지도 (테마마다)
  useEffect(() => {
    const m = map.current
    if (!m) return
    tiles.current?.remove()
    tiles.current = null
    if (fallback) return
    let errors = 0
    const t = L.tileLayer(tileUrl(theme), { maxZoom: 18, crossOrigin: true })
    t.on('tileerror', () => { if (++errors >= 4) setFallback(true) })
    t.addTo(m).bringToBack()
    tiles.current = t
  }, [theme, fallback])

  // 시군구 경계 · 수도권 밖 흰 막
  const [byGu, setByGu] = useState<Map<string, Gu>>(new Map())   // 시군구 이름은 세 지역에서 겹치지 않는다
  useEffect(() => {
    const m = map.current
    if (!m || !Object.keys(guGeo).length) return
    const layer = L.layerGroup().addTo(m)
    const world: L.LatLngTuple[] = [[30, 120], [30, 135], [45, 135], [45, 120]]
    const all = (Object.entries(guGeo) as [Area, Geo][]).flatMap(([a, g]) => g.features.map((f) => ({ a, f })))
    L.polygon([world, ...all.flatMap(({ f }) => rings(f.geometry))] as L.LatLngExpression[][], { className: 'mask', interactive: false, stroke: false }).addTo(layer)
    const g = new Map<string, Gu>()
    for (const { a, f } of all) {
      const line = L.polygon(rings(f.geometry), { className: 'gu-line', interactive: false, fill: false }).addTo(layer)
      g.set(f.properties.sig_kor_nm, { area: a, line, at: line.getCenter() })   // getCenter는 지도에 있는 경계에서만 된다
    }
    setByGu(g)
    return () => { layer.remove() }
  }, [guGeo])
  const byDong = useMemo(() => new Map(Object.values(dongGeo).flatMap((g) => g.features.map((f) =>
    [f.properties.emd_cd, L.polygon(rings(f.geometry), { className: 'dong-line', interactive: false, fill: false })] as const))), [dongGeo])

  // 화면에 걸친 지역 → 동 경계와 옆 지역 자료
  useEffect(() => {
    const m = map.current
    if (!m) return
    const side = (b: L.LatLngBounds) => ({ south: b.getSouth(), north: b.getNorth(), west: b.getWest(), east: b.getEast() })
    const seen = areasInView(side(m.getBounds()), zoom, [...byGu.values()].map((g) => ({ area: g.area, ...side(g.line.getBounds()) }))).filter((a) => areas.includes(a) || a === area)
    setInView((old) => (old.join() === seen.join() ? old : seen))
    const need = seen.filter((a) => a !== area)
    if (need.length) cb.current.onNeed(need)
  }, [view, zoom, byGu, area, areas])

  // 초점 표시: 고른 지역 테두리와 그 안의 동 경계 · 학교 점
  useEffect(() => {
    const fl = focusLayer.current
    if (!fl) return
    fl.clearLayers()
    if (focus?.gu) {
      for (const [name, g] of byGu) if (within(name, focus.gu)) L.polygon(g.line.getLatLngs() as L.LatLngExpression[][], { className: 'focus-line', interactive: false, fill: false }).addTo(fl)
      for (const dn of data?.dong ?? []) if (within(dn.gu, focus.gu)) byDong.get(dn.code)?.addTo(fl)
    }
    if (focus?.point) L.circleMarker([focus.point.lat, focus.point.lon], { radius: 7, className: 'school-dot' }).bindTooltip(focus.point.label, { permanent: true, direction: 'top' }).addTo(fl)
  }, [focus, data, byGu, byDong])

  // 초점으로 이동: 지역 · 학교 · 단지 (사용자 동작에 따른 것, 움직임 줄이기 설정이면 바로).
  // 한 초점에 한 번만 — 경계 · 옆 지역 자료가 늦게 와도 사용자가 옮긴 지도를 되돌리지 않게
  const moved = useRef('')
  // 확대 · 축소가 움직이는 동안 온 이동 명령은 Leaflet이 버린다 → 끝난 뒤 마지막 것만 다시 (빨리 눌러도 지도가 엉뚱한 곳에 남지 않게)
  const waiting = useRef<(() => void) | null>(null)
  const travel = (m: L.Map, f: () => void) => {
    if (!(m as unknown as { _animatingZoom?: boolean })._animatingZoom) { f(); return }
    if (!waiting.current) m.once('zoomend', () => { const last = waiting.current; waiting.current = null; last?.() })
    waiting.current = f
  }
  const was = useRef<{ focus: boolean; area: Area }>({ focus: false, area: area ?? 'seoul' })
  useEffect(() => {
    const m = map.current
    if (!m || !area) return
    const key = JSON.stringify([focus, selected, area])
    if (moved.current === key) return
    const animate = !reduced()
    const done = () => { moved.current = key; was.current = { focus: !!focus, area } }
    if (selected) {
      const sel = [data, ...near].flatMap((d) => d?.complexes ?? []).find((c) => c.id === selected)
      if (!sel) return
      done()
      // 단지 패널이 가리지 않는 곳 가운데에: 넓으면 오른쪽 412px를 뺀 왼쪽, 좁으면 시트 위 38%
      travel(m, () => {
        m.setView([sel.lat, sel.lon], Math.max(m.getZoom(), 15), { animate: false })
        m.panBy(narrow() ? [0, Math.round(window.innerHeight * 0.31)] : [206, 0], { animate: false })
      })
      return
    }
    if (focus?.gu) {
      const target = focus.dong ? data?.dong.find((x) => x.gu === focus.gu && x.dong === focus.dong) : undefined
      if (focus.dong && !data) return
      const lines = target ? [byDong.get(target.code)] : [...byGu].filter(([name]) => within(name, focus.gu!)).map(([, g]) => g.line)
      const b = L.latLngBounds([])
      for (const l of lines) if (l) b.extend(l.getBounds())
      if (b.isValid()) { done(); travel(m, () => m.fitBounds(b, { animate, ...pad() })) }
      return
    }
    if (focus) {
      if (!data) return
      const pts = data.complexes.filter((c) => focus.ids?.includes(c.id)).map((c) => [c.lat, c.lon] as L.LatLngTuple)
      if (focus.point) pts.push([focus.point.lat, focus.point.lon])
      done()
      if (pts.length) travel(m, () => m.fitBounds(L.latLngBounds(pts), { animate, maxZoom: 16, ...pad() }))
      return
    }
    const fit = fitHome(was.current, { focus: false, area })
    done()
    if (fit) travel(m, () => m.fitBounds(WHOLE[area], { animate, ...homePad() }))
  }, [focus, selected, area, data, near, byGu, byDong])
  useEffect(() => { const m = map.current; if (m && home && area) travel(m, () => m.fitBounds(WHOLE[area], { animate: !reduced(), ...homePad() })) }, [home])   // eslint-disable-line react-hooks/exhaustive-deps

  // 말풍선
  useEffect(() => {
    const m = map.current
    const layer = pins.current
    if (!m || !layer) return
    layer.clearLayers()   // 지역을 바꾸고 자료를 기다리거나 못 받은 동안 앞 지역 말풍선이 남지 않게
    if (!data) return
    const lv = level(zoom)
    const chosen = area ?? 'seoul'
    const label = (name: string, r: { n: number; value: number }) => `${name}, ${T.kinds[data.kind]} ${T.pinCount(r.n)}의 ${T.pinUnit} 가운데 값 ${won(r.value)}`
    if (lv === 'gu') {
      // 요약이 아직 안 왔으면 고른 지역만. 색은 늘 고른 지역 기준
      const own = { gu: data.gu.map((g) => ({ ...g, area: chosen })) }
      const rows = !summary ? guPins(own, chosen) : zoom < FAR ? farPins(summary, chosen) : guPins(summary, chosen)
      const items = rows.flatMap((g) => {
        const parts = [...byGu].filter(([name, x]) => x.area === g.area && (g.gu ? within(name, g.gu) : !ISLANDS.includes(name))).map(([, x]) => x)
        if (!parts.length) return []
        // 여러 구를 묶은 말풍선(수원시 · 서울)은 묶음 가운데에
        const at = parts.length === 1 ? parts[0].at : parts.reduce((b, x) => b.extend(x.line.getBounds()), L.latLngBounds([])).getCenter()
        const icon = pinHtml(`area s${step(g.value, data.breaks.gu)}`, g.label, won(g.value), label(g.label, g), T.pinUnit, T.pinCount(g.n))
        return [{ id: g.id, marker: L.marker(at, { icon, keyboard: false }).on('click', () => (g.gu ? cb.current.onRegion(g.area, g.gu) : cb.current.onArea(g.area))) }]
      })
      placeApart(layer, items)
    } else if (lv === 'dong') {
      const b = m.getBounds()
      const dongs = [data, ...near].flatMap((x) => x.dong.map((d) => ({ ...d, area: x === data ? chosen : (x.area ?? 'seoul') })))
      const items = byArea(dongs, chosen).flatMap((d) => {
        const poly = byDong.get(d.code)
        const at = poly?.getBounds().getCenter()   // 지도에 올리지 않은 동 경계라 getCenter 대신 경계 상자 가운데
        // 같은 경계 코드에 주소상 동 이름이 다른 행이 있다(경계 위 단지, 설계 5-4) → 코드만으로 구분하면 둘 다 남아 같은 자리에 겹친다
        if (!poly || !at || !b.contains(at)) return []
        const icon = pinHtml(`area s${step(d.value, data.breaks.dong)}`, d.dong, won(d.value), label(`${d.gu} ${d.dong}`, d), T.pinUnit, T.pinCount(d.n))
        return [{ id: `${d.code}|${d.gu}|${d.dong}`, marker: L.marker(at, { icon, keyboard: false }).on('click', () => cb.current.onRegion(d.area, d.gu, d.dong)) }]
      })
      placeApart(layer, items)
    } else {
      const b = m.getBounds()
      const shown = visiblePins([data, ...near].flatMap((x) => x.complexes), { south: b.getSouth(), north: b.getNorth(), west: b.getWest(), east: b.getEast() }, MAX_PINS * 4, selected)
      const items = shown.map((c) => ({ id: c.id, marker: complexPin(c, data.breaks.complex, c.id === selected || c.id === hovered).on('click', () => cb.current.onSelect(c.id)) }))
      placeApart(layer, items, selected, MAX_PINS)
    }
  }, [data, near, summary, area, view, zoom, byGu, byDong, selected, hovered])

  const lv = level(zoom)
  return (
    <div className="map-shell">
      <div ref={box} className={`map map-${theme}${fallback ? ' map-fallback' : ''}`} data-fallback={fallback ? 'true' : 'false'} />
      {data && <Legend title={lv === 'gu' ? T.legendGu(area ?? 'seoul') : T.legend[lv]} base={areas.length > 1 ? T.legendArea(area ?? 'seoul') : ''} breaks={data.breaks[lv]} level={lv} note={data.kind === 'officetel' ? T.legendMedianO : T.legendMedian} />}
      {fallback && <p className="map-note" role="status">{T.mapFallback}</p>}
    </div>
  )
}

// 범례: 확대 단계에 따라 제목만 바뀐다 (구 · 동 · 단지 3.3㎡(평)당), 색 + 글자
function Legend({ title, base, breaks, level, note }: { title: string; base: string; breaks: number[]; level: Level; note: string }) {
  const labels = [T.legendBelow(won(breaks[0])), T.legendUpTo(won(breaks[1])), T.legendUpTo(won(breaks[2])), T.legendUpTo(won(breaks[3])), T.legendAbove(won(breaks[3]))]
  return (
    <div className="legend" aria-label={title}>
      <b>{title}</b>
      {base && <small className="legend-base">{base}</small>}
      {level !== 'complex' && <small className="legend-note">{note}</small>}
      {labels.map((l, i) => <span key={i}><i className={`sw s${i}`} />{l}</span>)}
      <span><i className="sw hollow" />{T.pinHard}</span>
    </div>
  )
}

function complexPin(c: MapComplex, breaks: number[], on: boolean): L.Marker {
  const name = c.name.length > 7 ? `${c.name.slice(0, 6)}…` : c.name
  const cls = `${on ? 'on' : `s${step(c.value, breaks)}`}${c.judgeable ? '' : ' hollow'} complex`
  const label = `${c.name}, 예상 거래가 ${won(c.total)}${c.judgeable ? '' : `, ${T.pinHard}`}`
  return L.marker([c.lat, c.lon], { icon: pinHtml(cls, name, wonShort(c.total), label, c.judgeable ? '' : T.pinHard), keyboard: false, zIndexOffset: on ? 1000 : 0 })
}
