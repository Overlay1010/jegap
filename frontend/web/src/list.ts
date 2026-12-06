// 지역 · 학교 목록의 정렬 · 거르기 (설계 4-3). 값은 /api/map 그대로 — 계산하지 않고 순서만 바꾼다
import type { MapComplex } from './api.ts'

export type Sort = 'households' | 'value_desc' | 'value_asc' | 'name'
export type Band = 'all' | 'le60' | '60to85' | 'gt85'   // 첫 화면 평형(area) 기준

const inBand = (a: number, b: Band) => b === 'all' || (b === 'le60' ? a <= 60 : b === '60to85' ? a > 60 && a <= 85 : a > 85)

export function sortFilter(rows: MapComplex[], sort: Sort, band: Band): MapComplex[] {
  const cmp: Record<Sort, (x: MapComplex, y: MapComplex) => number> = {
    households: (x, y) => (y.households ?? -1) - (x.households ?? -1),
    value_desc: (x, y) => y.value - x.value,
    value_asc: (x, y) => x.value - y.value,
    name: (x, y) => x.name.localeCompare(y.name, 'ko'),
  }
  return rows.filter((r) => inBand(r.area, band)).sort(cmp[sort])
}
