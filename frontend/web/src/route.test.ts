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
