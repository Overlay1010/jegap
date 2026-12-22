// node --test (Node 내장, 의존성 없음). 호가 자릿수 실수가 판정을 망치는 가장 흔한 실수일 것이라(설계 6-2, 추정) 해석 규칙을 고정한다
import { korDate } from './copy.ts'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { area, parseAsking, won } from './format.ts'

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

test('화면 날짜', () => {
  assert.equal(korDate('2026-12-04'), '2026년 12월 4일')
  assert.equal(korDate('2026-10'), '2026년 10월')
})

test('말풍선 짧은 금액 · 5단계', async () => {
  const { wonShort, step } = await import('./format.ts')
  assert.equal(won(284939), '28억 4,939만')
  assert.equal(wonShort(284939), '28.5억')
  assert.equal(wonShort(100000), '10.0억')
  assert.equal(wonShort(4527), '4,527만')
  const br = [2402, 3186, 4173, 6004]
  assert.equal(step(3000, br), 1)
  assert.equal(step(3186, br), 2)   // 경계값은 위 단계 (분위수 경계 이상)
  assert.equal(step(100, br), 0)
  assert.equal(step(9000, br), 4)
})

test('면적 표시: ㎡ 먼저, 괄호에 실평(전용 평) (반올림, 1평 = 3.3058㎡)', () => {
  assert.equal(area(84), '84㎡(실 25평)')
  assert.equal(area(85), '85㎡(실 26평)')
  assert.equal(area(59), '59㎡(실 18평)')
  assert.equal(area(114), '114㎡(실 34평)')
  assert.equal(area(85, 110.17), '85㎡(33평형 · 실 26평)')   // 공급면적을 아는 평형만 (사용자 2026-12-07)
})
