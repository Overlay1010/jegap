import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { JUDGMENT, T } from '../src/copy.ts'
import { won, wonShort } from '../src/format.ts'

const F = (n: string) => JSON.parse(readFileSync(join(import.meta.dirname, 'fixtures', `${n}.json`), 'utf-8'))
const ids = F('ids') as { helio: string; area: number; floor: number }
const map = F('map'), fair = F('fair'), judge = F('judge')
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const EMPTY = { items: [], regions: [], schools: [] }

async function fake(page: Page, tiles: 'ok' | 'fail' = 'ok') {
  await page.route('https://api.vworld.kr/**', (r) => (tiles === 'ok' ? r.fulfill({ body: PNG, contentType: 'image/png' }) : r.abort()))
  await page.route('**/api/**', (r) => {
    const u = new URL(r.request().url())
    const p = decodeURIComponent(u.pathname)
    const json = (b: unknown) => r.fulfill({ json: b })
    if (p === '/api/meta') return json(F('meta'))
    if (p === '/api/map') return json(map)
    if (p === '/api/complexes') { try { return json(F(`search-${u.searchParams.get('q')}`)) } catch { return json(EMPTY) } }
    if (p === `/api/complexes/${ids.helio}`) return json(F('profile'))
    if (p === `/api/complexes/${ids.helio}/fair-price`) return json(fair)
    if (p === `/api/complexes/${ids.helio}/trades`) return json(F('trades'))
    if (p.startsWith('/api/regions/')) return json(F('flow'))
    if (p === '/api/judgments') return json(judge)
    if (p.startsWith('/api/schools/')) return json(F('school'))
    return r.fulfill({ status: 404, json: { detail: 'not recorded' } })
  })
}

let errors: string[] = []
test.beforeEach(async ({ page }) => {
  errors = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', (e) => errors.push(String(e)))
})
test.afterEach(() => { expect(errors, '콘솔 오류 0').toEqual([]) })

const wide = (page: Page) => (page.viewportSize()?.width ?? 0) >= 960

test('첫 화면 → 지역 검색 → 단지 → 층 · 호가 → 결과 카드', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(page.getByRole('heading', { name: T.homeTitle })).toBeVisible()
  await page.getByRole('combobox').fill('송파')
  await page.getByRole('option', { name: /^지역\s*송파구/ }).click()
  const n = map.complexes.filter((c: unknown[]) => c[2] === '송파구').length
  await expect(page.getByText(T.regionCount('송파구', n))).toBeVisible()
  const row = page.locator('.cx-list a', { hasText: '헬리오시티' })
  const total = won(fair.total)
  await expect(row).toContainText(total)
  await row.click()
  // 같은 단지 값이 목록 · 패널 · 지도 말풍선에서 같다 (설계 1장 실패 조건)
  await expect(page.locator('.summary .big')).toHaveText(total)
  await expect(page.locator('.summary')).toContainText(T.fairOf(ids.area))
  if (wide(page)) await expect(page.locator('.pin.on')).toContainText(wonShort(fair.total))
  await page.locator('#j-floor').selectOption(String(ids.floor))
  await page.locator('#j-ask').fill('28억')
  await page.getByRole('button', { name: T.judge, exact: true }).click()
  await expect(page.locator('.result h3')).toHaveText(JUDGMENT[judge.judgment].label)
  await expect(page.locator('.bar-mark')).toBeVisible()
})

test('하단 개인정보 안내 링크', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await page.getByRole('link', { name: T.privacyLink }).click()
  await expect(page.getByRole('heading', { name: T.privacyTitle })).toBeVisible()
  await expect(page.locator('.doc tr')).toHaveCount(T.privacyRows.length)
  await expect(page.getByText(T.privacyTiles)).toBeVisible()
})

test('옛 판정 주소로 들어와도 단지 패널 · 층이 열린다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}/judge?area=${ids.area}&floor=${ids.floor}`)
  await expect(page.locator('#j-floor')).toHaveValue(String(ids.floor))
  await expect(page.locator('.dline.on')).toContainText(T.thisHome)
})

test('학교 검색: 배정 단지 목록 · 학구도 안내', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/school/${encodeURIComponent('서울잠실초등학교')}`)
  await expect(page.getByText(T.schoolNote('2026-09-20'))).toBeVisible()
  await expect(page.locator('.cx-list li')).toHaveCount(F('school').complex_ids.length)
})

test('배경지도가 안 와도 경계 · 검색 · 목록은 된다', async ({ page }) => {
  await fake(page, 'fail')
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  await expect(page.locator('.map')).toHaveAttribute('data-fallback', 'true')
  await expect(page.locator('path.gu-line').first()).toBeAttached()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  errors = errors.filter((e) => !e.includes('net::ERR_FAILED'))   // 일부러 막은 타일 요청
})

test('키보드만으로 첫 화면 → 결과 카드', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(page.getByRole('combobox')).toBeFocused()   // 첫 화면 검색칸에 바로 커서
  await page.keyboard.type('헬리오시티')
  await expect(page.getByRole('option').first()).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page.locator('.summary .big')).toBeVisible()
  // 패널이 열리면 초점이 패널 제목으로 간다 (지도 말풍선 수십 개를 Tab으로 지나지 않게)
  await expect(page.locator('.panel-right h1')).toBeFocused()
  for (let i = 0; i < 25 && !(await page.locator('#j-floor').evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press('Tab')
  await page.keyboard.type(`${ids.floor}`)
  await expect(page.locator('#j-floor')).toHaveValue(String(ids.floor))
  await page.keyboard.press('Tab')
  await page.keyboard.type('28억')
  await page.keyboard.press('Enter')
  await expect(page.locator('.result h3')).toHaveText(JUDGMENT[judge.judgment].label)
})

test('닫기: 바로 들어온 단지는 평형을 바꿔도 한 번에 첫 화면으로', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeVisible()
  const chips = page.locator('.chips .chip')
  await chips.nth(0).click()
  await chips.nth(1).click()
  await page.getByRole('button', { name: T.close }).click()
  await expect(page).toHaveURL(/#\/$/)
  await expect(page.locator('.panel-right')).toHaveCount(0)
})

test('닫기: 목록에서 연 단지는 목록으로 돌아간다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  await page.locator('.cx-list a', { hasText: '헬리오시티' }).click()
  await page.locator('.chips .chip').nth(0).click()
  await page.getByRole('button', { name: T.close }).click()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
})

test('첫 화면 카드는 다른 화면을 보고 돌아와도 다시 펴진다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await page.getByRole('combobox').fill('송파')
  await page.getByRole('option', { name: /^지역\s*송파구/ }).click()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples[0] })).toBeVisible()
  await expect(page.getByRole('link', { name: T.privacyLink })).toBeVisible()
})

// 로고(제값) = 첫 화면 + 서울 전체 지도 (사용자 2026-12-06 "제값 눌렀을 때 홈으로 안 가져")
test('로고를 누르면 첫 화면 카드와 서울 전체(구 말풍선)로 돌아온다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/complex/${ids.helio}`)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples[0] })).toBeVisible()
  await expect(page.getByLabel(T.legend.gu)).toBeVisible()   // 구 단계 (휴대폰은 겹치는 구 말풍선을 숨겨 특정 구 이름으로 보면 안 됨)
  await expect(page.locator('.pin', { hasText: '헬리오시티' })).toHaveCount(0)
})

test('첫 화면에서 지도를 확대한 뒤 로고를 누르면 서울 전체로 돌아온다', async ({ page }) => {
  await fake(page)
  test.skip(!wide(page), '휴대폰 흉내에서는 휠 확대가 안 됨 (손가락 확대는 같은 코드 길)')
  await page.goto('/#/')
  await expect(page.locator('.pin', { hasText: '송파구' })).toBeVisible()
  const box = (await page.locator('.pin', { hasText: '송파구' }).boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y - 30)
  for (let i = 0; i < 4; i++) { await page.mouse.wheel(0, -600); await page.waitForTimeout(400) }   // 휠 확대는 주소가 안 바뀜
  await expect(page.getByLabel(T.legend.gu)).toHaveCount(0)   // 구 단계를 벗어남
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByLabel(T.legend.gu)).toBeVisible()   // 구 단계 (휴대폰은 겹치는 구 말풍선을 숨겨 특정 구 이름으로 보면 안 됨)
})

// 말풍선끼리 겹치지 않는다 — 구 · 동 · 단지 단계 모두 (사용자 2026-12-06 "안 겹치게 해야 하는 거 아닌가")
async function overlaps(page: Page) {
  await page.waitForTimeout(600)   // 지도 이동 · 다시 그리기 끝
  return page.evaluate(() => {
    const els = [...document.querySelectorAll('.pin')].filter((e) => e.getBoundingClientRect().width > 0)
    const r = els.map((e) => e.getBoundingClientRect())
    const bad: string[] = []
    for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++) {
      const a = r[i], b = r[j]
      if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) bad.push(`${els[i].textContent} / ${els[j].textContent}`)
    }
    return { n: r.length, bad }
  })
}
test('말풍선끼리 겹치지 않는다 (구 · 동 · 단지)', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(page.locator('.pin').first()).toBeVisible()
  const gu = await overlaps(page)
  expect(gu.bad, `구 단계 ${gu.n}개`).toEqual([])
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  const dong = await overlaps(page)
  expect(dong.bad, `동 단계 ${dong.n}개`).toEqual([])
  await page.locator('.cx-list a', { hasText: '헬리오시티' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  const cx = await overlaps(page)
  expect(cx.bad, `단지 단계 ${cx.n}개`).toEqual([])
  expect(cx.n).toBeGreaterThan(0)
})
