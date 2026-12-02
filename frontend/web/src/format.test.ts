// node --test (Node 내장, 의존성 없음). 호가 자릿수 실수가 판정을 망치는 가장 흔한 실수일 것이라(설계 6-2, 추정) 해석 규칙을 고정한다
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseAsking, won } from './format.ts'

test('호가 입력 해석 (만원)', () => {
  const cases: [string, number | null][] = [
    ['12억 3천', 123000], ['12억3500', 123500], ['12억 3,500만', 123500], ['12억', 120000], ['12.5억', 125000],
    ['123000', 123000], ['9억 8천만원', 98000], ['12억3', 123000], ['', null], ['열두억', null], ['12억 3천 5백', null],
  ]
  for (const [text, want] of cases) assert.equal(parseAsking(text), want, text)
})

test('금액 표시', () => {
  assert.equal(won(123000), '12억 3,000만')
  assert.equal(won(120000), '12억')
  assert.equal(won(9500), '9,500만')
})
