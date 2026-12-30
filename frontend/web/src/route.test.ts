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

test('지역: 첫 화면 · 지역 · 학교 주소에 area, 없거나 모르면 서울', () => {
  assert.deepEqual(parse('#/?area=gyeonggi'), { kind: 'home', area: 'gyeonggi' })
  assert.deepEqual(parse('#/?area=busan'), { kind: 'home' })
  assert.deepEqual(parse('#/?area=seoul'), { kind: 'home' })
  assert.deepEqual(parse('#/c/41450-1?area=84'), { kind: 'complex', id: '41450-1', area: 84, floor: undefined })   // 단지 주소의 area는 평형 그대로
  assert.equal(href({ kind: 'home', area: 'incheon' }), '#/?area=incheon')
  assert.equal(href({ kind: 'home', type: 'officetel', area: 'gyeonggi' }), '#/?kind=officetel&area=gyeonggi')
  assert.equal(href({ kind: 'school', name: '계성초등학교', area: 'gyeonggi' }), `#/school/${encodeURIComponent('계성초등학교')}?area=gyeonggi`)
  for (const r of [{ kind: 'home', area: 'gyeonggi' }, { kind: 'region', gu: '성남시 분당구', dong: '정자동', area: 'gyeonggi' }, { kind: 'region', gu: '연수구', dong: undefined, type: 'officetel', area: 'incheon' },
    { kind: 'school', name: '삼성초등학교(안양시)', area: 'gyeonggi' }] as const) assert.deepEqual(parse(href(r)), r)
})
