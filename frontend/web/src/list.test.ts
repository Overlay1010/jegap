import { test } from 'node:test'
import assert from 'node:assert/strict'
import { sortFilter } from './list.ts'
import type { MapComplex } from './api.ts'

const c = (id: string, households: number, value: number, area: number, name = id): MapComplex =>
  ({ id, name, gu: '송파구', dong: '가락동', lat: 0, lon: 0, households, builtYear: 2000, area, total: 0, value, judgeable: true })
const rows = [c('a', 100, 5000, 59.9, '나'), c('b', 900, 3000, 84.9, '가'), c('c', 500, 7000, 60.4, '다'), c('d', null as unknown as number, 4000, 114.8, '라')]

test('정렬', () => {
  assert.deepEqual(sortFilter(rows, 'households', 'all').map((r) => r.id), ['b', 'c', 'a', 'd'])   // 세대수 없는 단지는 뒤로
  assert.deepEqual(sortFilter(rows, 'value_desc', 'all').map((r) => r.id), ['c', 'a', 'd', 'b'])
  assert.deepEqual(sortFilter(rows, 'value_asc', 'all').map((r) => r.id), ['b', 'd', 'a', 'c'])
  assert.deepEqual(sortFilter(rows, 'name', 'all').map((r) => r.id), ['b', 'a', 'c', 'd'])
})

test('평형 거르기 (첫 화면 평형 기준)', () => {
  assert.deepEqual(sortFilter(rows, 'households', 'le60').map((r) => r.id), ['a'])
  assert.deepEqual(sortFilter(rows, 'households', '60to85').map((r) => r.id), ['b', 'c'])  // 60 초과 ~ 85 이하
  assert.deepEqual(sortFilter(rows, 'households', 'gt85').map((r) => r.id), ['d'])
  assert.equal(rows[0].id, 'a')  // 원본 배열을 바꾸지 않는다
})
