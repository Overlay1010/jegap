// 배경지도 + 구 · 동 경계 + 가격 말풍선 (설계 docs/web-design.md 3-2 · 4-2 ~ 4-5).
// 배경지도 = 브이월드 WMTS (밝게 Base · 어둡게 midnight). 키가 없거나 타일이 안 오면 바탕색 + 경계만 그린다 (4-6) — 말풍선 · 목록 · 검색은 그대로.
import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { MapComplex, MapData } from '../api.ts'
import { step, won, wonShort } from '../format.ts'
import type { Theme } from '../theme.ts'
import { declutter, fitSeoul, level, type Level, visiblePins } from './pins.ts'
import { T } from '../copy.ts'
import './map.css'

export type Focus = { gu?: string; dong?: string; ids?: string[]; point?: { lat: number; lon: number; label: string } } | null

type Props = {
  data: MapData | undefined
  theme: Theme
  focus: Focus
  home?: number   // 바뀌면 서울 전체로 (로고)
  selected: string | null
  hovered?: string | null
  onSelect: (id: string) => void
  onRegion: (gu: string, dong?: string) => void
  onMoveStart?: () => void
}

type Geo = GeoJSON.FeatureCollection<GeoJSON.Polygon | GeoJSON.MultiPolygon, Record<string, string>>

const KEY = import.meta.env.VITE_VWORLD_KEY as string | undefined
const SEOUL: L.LatLngBoundsExpression = [[37.428, 126.764], [37.702, 127.184]]   // 구 경계 GeoJSON의 실제 범위 (넓게 잡으면 휴대폰에서 서울이 작아져 구 말풍선이 더 숨음)
const MAX_PINS = 60   // 단지 말풍선 최대 수 (저사양 기기, 설계 7 성능 측정으로 조정)
const PIN_GAP = 4   // 말풍선 사이 띄움 (px)
// 패널이 가리는 쪽을 비워 두고 맞춘다: 넓은 화면 = 왼쪽 목록(380) · 오른쪽 단지 패널(400), 좁은 화면 = 아래 시트(62%)
const narrow = () => window.innerWidth < 960
const pad = (): L.FitBoundsOptions => (narrow()
  ? { paddingTopLeft: [16, 70], paddingBottomRight: [16, Math.round(window.innerHeight * 0.62)] }
  : { paddingTopLeft: [404, 80], paddingBottomRight: [24, 24] })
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

export default function MapView({ data, theme, focus, selected, hovered, home = 0, onSelect, onRegion, onMoveStart }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const tiles = useRef<L.TileLayer | null>(null)
  const pins = useRef<L.LayerGroup | null>(null)
  const focusLayer = useRef<L.LayerGroup | null>(null)
  const [geo, setGeo] = useState<{ gu: Geo; dong: Geo } | null>(null)
  const [fallback, setFallback] = useState(!KEY)
  const [view, setView] = useState(0)   // 지도 이동 · 확대 때마다 말풍선 다시 그리기
  const [zoom, setZoom] = useState(11)
  const cb = useRef({ onSelect, onRegion, onMoveStart })
  useEffect(() => { cb.current = { onSelect, onRegion, onMoveStart } }, [onSelect, onRegion, onMoveStart])

  // 지도 · 경계 한 번
  useEffect(() => {
    const m = L.map(box.current!, { zoomControl: false, attributionControl: true, minZoom: 10, maxZoom: 18, zoomSnap: 0.25 })   // 0.25: 휴대폰에서 서울이 폭에 꼭 맞게 (0.5면 한 단계 작게 잡혀 구 말풍선이 더 숨음)
    m.fitBounds(SEOUL)
    L.control.zoom({ position: 'bottomleft' }).addTo(m)
    m.attributionControl.setPrefix(false).addAttribution(T.mapAttribution)
    m.on('moveend zoomend', () => { setView((v) => v + 1); setZoom(m.getZoom()) })
    m.on('dragstart', () => cb.current.onMoveStart?.())   // 사용자가 끌 때만 (코드가 부르는 fitBounds의 zoomstart는 빼고)
    pins.current = L.layerGroup().addTo(m)
    focusLayer.current = L.layerGroup().addTo(m)
    map.current = m
    Promise.all(['gu', 'dong'].map((k) => fetch(`/boundary/seoul_${k}.geojson`).then((r) => r.json() as Promise<Geo>)))
      .then(([gu, dong]) => setGeo({ gu, dong }))
      .catch(() => setGeo(null))
    return () => { m.remove(); map.current = null }
  }, [])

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

  // 경계 · 서울 밖 흰 막
  const [byGu, setByGu] = useState<Map<string, L.Polygon>>(new Map())
  const [guAt, setGuAt] = useState<Map<string, L.LatLng>>(new Map())   // 구 말풍선 자리 (지도에 올린 직후 계산 — getCenter는 지도에 있는 경계에서만 된다)
  const [byDong, setByDong] = useState<Map<string, L.Polygon>>(new Map())
  useEffect(() => {
    const m = map.current
    if (!m || !geo) return
    const layer = L.layerGroup().addTo(m)
    const world: L.LatLngTuple[] = [[30, 120], [30, 135], [45, 135], [45, 120]]
    const holes = geo.gu.features.flatMap((f) => rings(f.geometry))
    L.polygon([world, ...holes] as L.LatLngExpression[][], { className: 'mask', interactive: false, stroke: false }).addTo(layer)
    const g = new Map<string, L.Polygon>()
    const at = new Map<string, L.LatLng>()
    for (const f of geo.gu.features) {
      const poly = L.polygon(rings(f.geometry), { className: 'gu-line', interactive: false, fill: false }).addTo(layer)
      g.set(f.properties.sig_kor_nm, poly)
      at.set(f.properties.sig_kor_nm, poly.getCenter())
    }
    setGuAt(at)
    const d = new Map<string, L.Polygon>()
    for (const f of geo.dong.features) d.set(f.properties.emd_cd, L.polygon(rings(f.geometry), { className: 'dong-line', interactive: false, fill: false }))
    setByGu(g)
    setByDong(d)
    return () => { layer.remove() }
  }, [geo])

  // 초점: 지역 · 학교 · 단지로 이동 (사용자 동작에 따른 것, 움직임 줄이기 설정이면 바로)
  const hadFocus = useRef(false)
  useEffect(() => {
    const m = map.current
    const fl = focusLayer.current
    if (!m || !fl || !data) return
    fl.clearLayers()
    const animate = !reduced()
    const sel = selected ? data.complexes.find((c) => c.id === selected) : undefined
    if (focus?.gu) {
      const gu = byGu.get(focus.gu)
      if (gu) L.polygon(gu.getLatLngs() as L.LatLngExpression[][], { className: 'focus-line', interactive: false, fill: false }).addTo(fl)
      for (const dn of data.dong.filter((x) => x.gu === focus.gu)) byDong.get(dn.code)?.addTo(fl)
    }
    if (focus?.point) L.circleMarker([focus.point.lat, focus.point.lon], { radius: 7, className: 'school-dot' }).bindTooltip(focus.point.label, { permanent: true, direction: 'top' }).addTo(fl)
    if (sel) {
      // 단지 패널이 가리지 않는 곳 가운데에: 넓으면 오른쪽 412px를 뺀 왼쪽, 좁으면 시트 위 38%
      m.setView([sel.lat, sel.lon], Math.max(m.getZoom(), 15), { animate: false })
      m.panBy(narrow() ? [0, Math.round(window.innerHeight * 0.31)] : [206, 0], { animate: false })
      return
    }
    const target = focus?.dong ? data.dong.find((x) => x.gu === focus.gu && x.dong === focus.dong) : undefined
    const poly = target ? byDong.get(target.code) : focus?.gu ? byGu.get(focus.gu) : undefined
    if (poly) { m.fitBounds(poly.getBounds(), { animate, ...pad() }); return }
    if (focus?.ids?.length) {
      const pts = data.complexes.filter((c) => focus.ids!.includes(c.id)).map((c) => [c.lat, c.lon] as L.LatLngTuple)
      if (focus.point) pts.push([focus.point.lat, focus.point.lon])
      if (pts.length) m.fitBounds(L.latLngBounds(pts), { animate, maxZoom: 16, ...pad() })
      return
    }
    if (fitSeoul(hadFocus.current, !!focus)) m.fitBounds(SEOUL, { animate })
  }, [focus, selected, data, byGu, byDong])
  useEffect(() => { hadFocus.current = !!focus }, [focus])
  useEffect(() => { if (home) map.current?.fitBounds(SEOUL, { animate: !reduced() }) }, [home])

  // 말풍선
  useEffect(() => {
    const m = map.current
    const layer = pins.current
    if (!m || !layer || !data) return
    layer.clearLayers()
    const lv = level(zoom)
    const byN = <R extends { n: number }>(rows: R[]) => [...rows].sort((x, y) => y.n - x.n)   // 단지 수 큰 구 · 동이 먼저 자리를 잡는다
    if (lv === 'gu') {
      const items = byN(data.gu).flatMap((g) => {
        const at = guAt.get(g.gu)
        if (!at) return []
        const icon = pinHtml(`area s${step(g.value, data.breaks.gu)}`, g.gu, won(g.value), `${g.gu}, ${T.kinds[data.kind]} ${T.pinCount(g.n)}의 ${T.pinUnit} 가운데 값 ${won(g.value)}`, T.pinUnit, T.pinCount(g.n))
        return [{ id: g.gu, marker: L.marker(at, { icon, keyboard: false }).on('click', () => cb.current.onRegion(g.gu)) }]
      })
      placeApart(layer, items)
    } else if (lv === 'dong') {
      const b = m.getBounds()
      const items = byN(data.dong).flatMap((d) => {
        const poly = byDong.get(d.code)
        const at = poly?.getBounds().getCenter()   // 지도에 올리지 않은 동 경계라 getCenter 대신 경계 상자 가운데
        // 같은 경계 코드에 주소상 동 이름이 다른 행이 있다(경계 위 단지, 설계 5-4) → 코드만으로 구분하면 둘 다 남아 같은 자리에 겹친다
        if (!poly || !at || !b.contains(at)) return []
        const icon = pinHtml(`area s${step(d.value, data.breaks.dong)}`, d.dong, won(d.value), `${d.gu} ${d.dong}, ${T.kinds[data.kind]} ${T.pinCount(d.n)}의 ${T.pinUnit} 가운데 값 ${won(d.value)}`, T.pinUnit, T.pinCount(d.n))
        return [{ id: `${d.code}|${d.gu}|${d.dong}`, marker: L.marker(at, { icon, keyboard: false }).on('click', () => cb.current.onRegion(d.gu, d.dong)) }]
      })
      placeApart(layer, items)
    } else {
      const b = m.getBounds()
      const near = visiblePins(data.complexes, { south: b.getSouth(), north: b.getNorth(), west: b.getWest(), east: b.getEast() }, MAX_PINS * 4, selected)
      const items = near.map((c) => ({ id: c.id, marker: complexPin(c, data.breaks.complex, c.id === selected || c.id === hovered).on('click', () => cb.current.onSelect(c.id)) }))
      placeApart(layer, items, selected, MAX_PINS)
    }
  }, [data, view, zoom, guAt, byDong, selected, hovered])

  const lv = level(zoom)
  return (
    <div className="map-shell">
      <div ref={box} className={`map map-${theme}${fallback ? ' map-fallback' : ''}`} data-fallback={fallback ? 'true' : 'false'} />
      {data && <Legend title={T.legend[lv]} breaks={data.breaks[lv]} level={lv} note={data.kind === 'officetel' ? T.legendMedianO : T.legendMedian} />}
      {fallback && <p className="map-note" role="status">{T.mapFallback}</p>}
    </div>
  )
}

// 범례: 확대 단계에 따라 제목만 바뀐다 (구 · 동 · 단지 3.3㎡(평)당), 색 + 글자
function Legend({ title, breaks, level, note }: { title: string; breaks: number[]; level: Level; note: string }) {
  const labels = [T.legendBelow(won(breaks[0])), T.legendUpTo(won(breaks[1])), T.legendUpTo(won(breaks[2])), T.legendUpTo(won(breaks[3])), T.legendAbove(won(breaks[3]))]
  return (
    <div className="legend" aria-label={title}>
      <b>{title}</b>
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
