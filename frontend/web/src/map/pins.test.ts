import { test } from 'node:test'
import assert from 'node:assert/strict'
import { areasInView, farPins, level, visiblePins, within } from './pins.ts'
import type { MapComplex, Summary } from '../api.ts'

test('확대 단계 → 말풍선 종류', () => {
  assert.equal(level(11), 'gu')
  assert.equal(level(12), 'dong')
  assert.equal(level(13), 'dong')
  assert.equal(level(14), 'complex')
  assert.equal(level(16), 'complex')
})

const c = (id: string, lat: number, lon: number, households: number | null): MapComplex =>
  ({ id, name: id, gu: '송파구', dong: '가락동', lat, lon, households, builtYear: 2000, area: 84.9, total: 1, value: 1, judgeable: true })

test('화면 안 단지만, 많으면 세대수 큰 순', () => {
  const rows = [c('a', 37.5, 127.1, 100), c('b', 37.5, 127.1, 900), c('out', 37.9, 127.1, 9999), c('c', 37.51, 127.11, null), c('d', 37.49, 127.09, 500)]
  const b = { south: 37.4, north: 37.6, west: 127.0, east: 127.2 }
  assert.deepEqual(visiblePins(rows, b, 10).map((r) => r.id), ['b', 'd', 'a', 'c'])
  assert.deepEqual(visiblePins(rows, b, 2).map((r) => r.id), ['b', 'd'])
  assert.deepEqual(visiblePins(rows, b, 10, 'c').map((r) => r.id).includes('c'), true)   // 고른 단지는 늘 보인다
  assert.deepEqual(visiblePins(rows, b, 1, 'c').map((r) => r.id), ['b', 'c'])
})

test('겹침 거르기: 실제 말풍선 크기(아래 가운데가 좌표)로 겹치면 뒤 것을 뺀다', async () => {
  const { declutter } = await import('./pins.ts')
  const pts = [
    { id: 'a', x: 100, y: 100, w: 120, h: 48 },
    { id: 'b', x: 150, y: 110, w: 120, h: 48 },   // a와 가로 50 · 세로 10 → 겹침
    { id: 'c', x: 300, y: 100, w: 120, h: 48 },
    { id: 'd', x: 100, y: 160, w: 120, h: 48 },   // 세로 60 떨어짐 → 안 겹침
    { id: 'e', x: 225, y: 100, w: 40, h: 20 },    // 작은 말풍선: c와 가로 75 < (40+120)/2=80 → 겹침
    { id: 'f', x: 400, y: 100, w: 160, h: 48 },   // 긴 이름: c와 가로 100 < (120+160)/2=140 → 겹침 (고정 크기 100이면 못 잡음)
  ]
  assert.deepEqual(declutter(pts).map((p) => p.id), ['a', 'c', 'd'])
  assert.deepEqual(declutter(pts, 'b').map((p) => p.id), ['b', 'c', 'd'])   // 고른 단지는 먼저 자리를 잡는다
  assert.deepEqual(declutter([{ id: 'a', x: 0, y: 0, w: 100, h: 40 }, { id: 'b', x: 102, y: 0, w: 100, h: 40 }], null, 4).map((p) => p.id), ['a'])   // 사이 띄움
})

test('지역 전체로 맞추는 때: 지역 · 학교를 보다가 첫 화면으로 올 때, 고른 지역이 바뀌었을 때 (단지 패널을 닫을 때는 보던 자리 유지)', async () => {
  const { fitHome } = await import('./pins.ts')
  assert.equal(fitHome({ focus: true, area: 'seoul' }, { focus: false, area: 'seoul' }), true)     // 지역 → 첫 화면
  assert.equal(fitHome({ focus: false, area: 'seoul' }, { focus: false, area: 'seoul' }), false)   // 단지 패널 닫기 (초점 없음 → 없음)
  assert.equal(fitHome({ focus: false, area: 'seoul' }, { focus: true, area: 'seoul' }), false)
  assert.equal(fitHome({ focus: false, area: 'seoul' }, { focus: false, area: 'gyeonggi' }), true)   // 지역 단추
})

const S: Summary = {
  kind: 'apartment',
  areas: [{ area: 'seoul', value: 5000, n: 500, base_date: 'd' }, { area: 'gyeonggi', value: 2000, n: 400, base_date: 'd' }, { area: 'incheon', value: 1500, n: 90, base_date: 'd' }],
  cities: [{ area: 'gyeonggi', city: '수원시', value: 2100, n: 250 }],
  gu: [{ area: 'seoul', gu: '송파구', value: 6000, n: 300 }, { area: 'seoul', gu: '중구', value: 5500, n: 200 }, { area: 'gyeonggi', gu: '수원시 장안구', value: 1900, n: 100 },
    { area: 'gyeonggi', gu: '수원시 영통구', value: 2300, n: 150 }, { area: 'gyeonggi', gu: '하남시', value: 3000, n: 150 }, { area: 'incheon', gu: '연수구', value: 1600, n: 60 }, { area: 'incheon', gu: '부평구', value: 1400, n: 30 }],
}

test('멀리서: 경기는 시 · 군 하나씩, 고르지 않은 서울 · 인천은 하나씩', () => {
  assert.deepEqual(farPins(S, 'gyeonggi').map((p) => p.label), ['서울', '인천', '수원시', '하남시'])   // 지역 하나를 나타내는 것 → 고른 지역 → 단지 수가 많은 순
  assert.deepEqual(farPins(S, 'seoul').map((p) => p.label), ['인천', '송파구', '중구', '수원시', '하남시'])
  assert.deepEqual(farPins(S, 'incheon').map((p) => p.label), ['서울', '연수구', '부평구', '수원시', '하남시'])
  assert.deepEqual(farPins(S, 'gyeonggi').find((p) => p.label === '서울'), { id: 'seoul', area: 'seoul', gu: undefined, label: '서울', value: 5000, n: 500 })
  assert.equal(farPins(S, 'seoul').find((p) => p.label === '수원시')!.gu, '수원시')
})

test('옆 지역 자료는 동이 보일 만큼 확대했을 때, 화면에 걸친 지역만', () => {
  const boxes = [{ area: 'seoul', south: 37.467, north: 37.54, west: 127.07, east: 127.16 }, { area: 'gyeonggi', south: 37.43, north: 37.49, west: 127.11, east: 127.18 },
    { area: 'incheon', south: 37.34, north: 37.42, west: 126.58, east: 126.7 }] as const
  const wirye = { south: 37.46, north: 37.496, west: 127.12, east: 127.17 }
  assert.deepEqual(areasInView(wirye, 11.9, boxes), [])
  assert.deepEqual(areasInView(wirye, 12.5, boxes), ['seoul', 'gyeonggi'])
  assert.deepEqual(areasInView({ south: 37.5, north: 37.53, west: 127.08, east: 127.1 }, 14, boxes), ['seoul'])
})

test('시 이름 · 읍 이름은 그 아래 구 · 리를 모두 품는다', () => {
  assert.equal(within('수원시 장안구', '수원시'), true)
  assert.equal(within('안중읍 현화리', '안중읍'), true)
  assert.equal(within('송파구', '송파구'), true)
  assert.equal(within('수원시장안구', '수원시'), false)
})
