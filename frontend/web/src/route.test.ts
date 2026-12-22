import { test } from 'node:test'
import assert from 'node:assert/strict'
import { href, parse } from './route.ts'

test('주소 해석', () => {
  assert.deepEqual(parse(''), { kind: 'home' })
  assert.deepEqual(parse('#/'), { kind: 'home' })
  assert.deepEqual(parse('#/c/11710-6299?area=85'), { kind: 'complex', id: '11710-6299', area: 85, floor: undefined })
  // 옛 판정 주소는 같은 단지 패널로 (설계 4-5)
  assert.deepEqual(parse('#/c/X/judge?area=85&floor=3'), { kind: 'complex', id: 'X', area: 85, floor: 3 })
  assert.deepEqual(parse(`#/region/${encodeURIComponent('송파구')}`), { kind: 'region', gu: '송파구', dong: undefined })
  assert.deepEqual(parse('#/region/송파구/가락동'), { kind: 'region', gu: '송파구', dong: '가락동' })
  assert.deepEqual(parse(`#/school/${encodeURIComponent('서울가락초등학교')}`), { kind: 'school', name: '서울가락초등학교' })
  assert.deepEqual(parse('#/privacy'), { kind: 'privacy' })
  assert.deepEqual(parse('#/없는화면'), { kind: 'home' })
})

test('주소 만들기 왕복', () => {
  for (const r of [{ kind: 'home' }, { kind: 'complex', id: 'X', area: 85, floor: 12 }, { kind: 'complex', id: 'X', area: undefined, floor: undefined },
    { kind: 'region', gu: '송파구', dong: '가락동' }, { kind: 'region', gu: '송파구', dong: undefined }, { kind: 'school', name: '서울가락초등학교' }, { kind: 'privacy' }] as const) {
    assert.deepEqual(parse(href(r)), r)
  }
})

test('주택 유형: 첫 화면 · 지역 주소에 kind, 없으면 아파트', () => {
  assert.deepEqual(parse('#/?kind=officetel'), { kind: 'home', type: 'officetel' })
  assert.deepEqual(parse('#/region/강서구?kind=officetel'), { kind: 'region', gu: '강서구', dong: undefined, type: 'officetel' })
  assert.deepEqual(parse('#/?kind=villa'), { kind: 'home' })
  assert.equal(href({ kind: 'home', type: 'officetel' }), '#/?kind=officetel')
  assert.equal(href({ kind: 'region', gu: '강서구', dong: '등촌동', type: 'officetel' }), `#/region/${encodeURIComponent('강서구')}/${encodeURIComponent('등촌동')}?kind=officetel`)
  for (const r of [{ kind: 'home', type: 'officetel' }, { kind: 'region', gu: '송파구', dong: '문정동', type: 'officetel' }] as const) assert.deepEqual(parse(href(r)), r)
})
