// 지도 말풍선 고르기 (설계 3-2 · 4-3). DOM · Leaflet을 쓰지 않는다 (node --test)
import type { MapComplex } from '../api.ts'

export type Level = 'gu' | 'dong' | 'complex'
export type Bounds = { south: number; north: number; west: number; east: number }

// 확대 단계: 서울 전체 = 구, 구 하나 = 동, 동 몇 개 = 단지 (화면 보고 바꾸면 테스트도 같이)
export function level(zoom: number): Level {
  return zoom < 12 ? 'gu' : zoom < 14 ? 'dong' : 'complex'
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

// 서울 전체로 맞추는 때: 지역 · 학교를 보다가 첫 화면으로 올 때만. 단지 패널을 닫을 때(초점 없음 → 없음)는 보던 자리를 지킨다
export function fitSeoul(hadFocus: boolean, hasFocus: boolean): boolean {
  return hadFocus && !hasFocus
}
