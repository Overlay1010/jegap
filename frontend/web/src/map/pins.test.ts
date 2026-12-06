import { test } from 'node:test'
import assert from 'node:assert/strict'
import { level, visiblePins } from './pins.ts'
import type { MapComplex } from '../api.ts'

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

test('서울 전체로 맞추는 때: 지역 · 학교를 보다가 첫 화면으로 올 때만 (단지 패널을 닫을 때는 보던 자리 유지)', async () => {
  const { fitSeoul } = await import('./pins.ts')
  assert.equal(fitSeoul(true, false), true)    // 지역 → 첫 화면
  assert.equal(fitSeoul(false, false), false)  // 단지 패널 닫기 (초점 없음 → 없음)
  assert.equal(fitSeoul(false, true), false)
  assert.equal(fitSeoul(true, true), false)
})
