// 지도 말풍선 고르기 (설계 3-2 · 4-3). DOM · Leaflet을 쓰지 않는다 (node --test)
import type { MapComplex, Summary } from '../api.ts'
import type { Area } from '../route.ts'

export type Level = 'gu' | 'dong' | 'complex'
export type Bounds = { south: number; north: number; west: number; east: number }

// 확대 단계: 서울 전체 = 구, 구 하나 = 동, 동 몇 개 = 단지 (화면 보고 바꾸면 테스트도 같이)
export function level(zoom: number): Level {
  return zoom < 12 ? 'gu' : zoom < 14 ? 'dong' : 'complex'
}

// 수원시 ⊃ 수원시 장안구, 안중읍 ⊃ 안중읍 현화리
export const within = (name: string, whole: string) => name === whole || name.startsWith(`${whole} `)

export type AreaPin = { id: string; area: Area; gu: string | undefined; label: string; value: number; n: number }   // gu가 없으면 지역 하나 (서울 · 인천)
export const FAR = 10.5   // 이보다 멀면 경기는 시 · 군 하나씩, 고르지 않은 서울 · 인천은 하나씩
const NAME: Record<Area, string> = { seoul: '서울', gyeonggi: '경기', incheon: '인천' }

// 고른 지역 먼저, 그다음 단지 수가 많은 순 — 겹치면 앞의 것이 남는다
export function byArea<R extends { n: number; area?: Area }>(rows: R[], area: Area): R[] {
  return [...rows].sort((x, y) => Number(y.area === area) - Number(x.area === area) || y.n - x.n)
}

export const guPins = (s: Pick<Summary, 'gu'>, area: Area): AreaPin[] => byArea(s.gu.map((g) => ({ id: g.gu, area: g.area, gu: g.gu, label: g.gu, value: g.value, n: g.n })), area)

export function farPins(s: Summary, area: Area): AreaPin[] {
  const pins = s.areas.flatMap((a): AreaPin[] => {
    if (a.area !== area && a.area !== 'gyeonggi') return [{ id: a.area, area: a.area, gu: undefined, label: NAME[a.area], value: a.value, n: a.n }]
    const cities = s.cities.filter((c) => c.area === a.area)
    const single = s.gu.filter((g) => g.area === a.area && !cities.some((c) => within(g.gu, c.city)))
    return [...cities.map((c) => ({ ...c, name: c.city })), ...single.map((g) => ({ ...g, name: g.gu }))]
      .map((x) => ({ id: x.name, area: x.area, gu: x.name, label: x.name, value: x.value, n: x.n }))
  })
  // '서울' · '인천'은 먼저: 뒤로 미루면 둘레의 경기 시 · 군에 밀려 어느 배율에서도 보이지 않는다 (2026-12-30 확인)
  return [...pins.filter((p) => !p.gu), ...byArea(pins.filter((p) => p.gu), area)]
}

// 옆 지역의 동 · 단지 자료를 받을 때. boxes = 시군구마다 하나 (경기 전체로 재면 서울 어디서나 걸린다)
export function areasInView(b: Bounds, zoom: number, boxes: readonly (Bounds & { area: Area })[]): Area[] {
  if (zoom < 12) return []
  const seen = new Set(boxes.filter((x) => x.south < b.north && x.north > b.south && x.west < b.east && x.east > b.west).map((x) => x.area))
  return (['seoul', 'gyeonggi', 'incheon'] as const).filter((a) => seen.has(a))
}

// 화면 안 단지 중 세대수 큰 순으로 max개 (겹침을 줄이는 기본). 고른 단지는 늘 넣는다
export function visiblePins(rows: MapComplex[], b: Bounds, max: number, selected?: string | null): MapComplex[] {
  const inside = rows.filter((r) => r.lat >= b.south && r.lat <= b.north && r.lon >= b.west && r.lon <= b.east)
  const top = [...inside].sort((x, y) => (y.households ?? -1) - (x.households ?? -1)).slice(0, max)
  const sel = selected ? inside.find((r) => r.id === selected) : undefined
  return sel && !top.includes(sel) ? [...top, sel] : top
}

// 화면 좌표(px)에서 말풍선끼리 겹치면 뒤 것을 뺀다. 점 = 말풍선 아래 가운데, w · h = 실제 크기, gap = 사이 띄움.
// 입력 순서 = 우선순위(단지는 세대수, 구 · 동은 단지 수 큰 순), 고른 단지는 맨 먼저 자리를 잡는다
export function declutter<P extends { id: string; x: number; y: number; w: number; h: number }>(pts: P[], selected?: string | null, gap = 0): P[] {
  const order = selected ? [...pts.filter((p) => p.id === selected), ...pts.filter((p) => p.id !== selected)] : pts
  const kept: P[] = []
  const apart = (k: P, p: P) => Math.abs(k.x - p.x) >= (k.w + p.w) / 2 + gap || Math.abs(k.y - k.h / 2 - (p.y - p.h / 2)) >= (k.h + p.h) / 2 + gap
  for (const p of order) if (kept.every((k) => apart(k, p))) kept.push(p)
  return kept
}

// 지역 전체로 맞추는 때: 지역 · 학교를 보다가 첫 화면으로 올 때, 고른 지역이 바뀌었을 때. 단지 패널을 닫을 때(초점 없음 → 없음)는 보던 자리를 지킨다
type At = { focus: boolean; area: Area }
export function fitHome(was: At, now: At): boolean {
  return !now.focus && (was.focus || was.area !== now.area)
}
