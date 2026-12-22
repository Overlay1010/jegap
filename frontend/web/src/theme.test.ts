import { test } from 'node:test'
import assert from 'node:assert/strict'
import { initialTheme } from './theme.ts'

test('처음 테마: 저장한 값 → 없으면 기기 설정', () => {
  assert.equal(initialTheme(null, true), 'dark')
  assert.equal(initialTheme(null, false), 'light')
  assert.equal(initialTheme('light', true), 'light')
  assert.equal(initialTheme('dark', false), 'dark')
  assert.equal(initialTheme('이상한값', true), 'dark')
})
