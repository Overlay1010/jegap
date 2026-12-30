import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { JUDGMENT, T } from '../src/copy.ts'
import { won, wonShort } from '../src/format.ts'

const F = (n: string) => JSON.parse(readFileSync(join(import.meta.dirname, 'fixtures', `${n}.json`), 'utf-8'))
const ids = F('ids') as { helio: string; area: number; floor: number }
const map = F('map'), fair = F('fair'), judge = F('judge')
const oids = F('o-ids') as { id: string; name: string; area: number; floor: number }
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
// 경기 · 인천 (2026-12-29): 실제 판에서 녹화한 단지 하나와 지도 일부. gg = 하남시 위례롯데캐슬, yp = 지수가 없는 양평군
const gg = F('gg-ids') as { id: string; name: string; gu: string; area: number; floor: number }
const ggMap = F('gg-map'), summary = F('summary')
const GG = 'gyeonggi' as const
const EMPTY = { items: [], regions: [], schools: [] }

type Net = { summary?: 'seoul' | 404; ggMap?: 500 }
let asked: string[] = []   // 받은 API 주소 (첫 화면에서 옆 지역 자료를 받지 않는지)
type Ai = { ask?: object[]; answer?: string; newlywed?: string; commute?: string; slowWhy?: number }
let sent: { path: string; body: Record<string, unknown> }[] = []   // AI 요청 본문 (직장이 B 요청에 섞이지 않는지 보려고)

async function fake(page: Page, tiles: 'ok' | 'fail' = 'ok', ai: Ai = {}, net: Net = {}) {
  await page.route('https://api.vworld.kr/**', (r) => (tiles === 'ok' ? r.fulfill({ body: PNG, contentType: 'image/png' }) : r.abort()))
  await page.route('**/api/**', (r) => {
    const u = new URL(r.request().url())
    const p = decodeURIComponent(u.pathname)
    const json = (b: unknown) => r.fulfill({ json: b })
    const area = u.searchParams.get('area')
    asked.push(p + u.search)
    if (p === '/api/meta') return json(F(u.searchParams.get('kind') === 'officetel' ? 'o-meta' : 'meta'))
    if (p === '/api/map/summary') {
      if (net.summary === 404) return r.fulfill({ status: 404, json: { detail: 'Not Found' } })
      const s = u.searchParams.get('kind') === 'officetel' ? F('o-summary') : summary
      return json(net.summary === 'seoul' ? { ...s, areas: s.areas.filter((x: { area: string }) => x.area === 'seoul'), cities: [], gu: s.gu.filter((x: { area: string }) => x.area === 'seoul') } : s)
    }
    if (p === '/api/map' && area === GG && net.ggMap) return r.fulfill({ status: 500, json: {} })
    if (p === '/api/map' && area === 'incheon') return json(F('ic-map'))
    if (p === '/api/map') return json(area === GG ? ggMap : u.searchParams.get('kind') === 'officetel' ? F('o-map') : map)
    if (/^\/api\/complexes\/41/.test(p)) return json(F(p.endsWith('/fair-price') ? 'gg-fair' : p.endsWith('/trades') ? 'gg-trades' : 'gg-profile'))   // 경기 단지는 어느 것을 눌러도 같은 응답
    if (p === '/api/regions/양평군/flow') return json(F('yp-flow'))
    if (p.startsWith('/api/regions/') && area === GG) return json(F('gg-flow'))
    if (p === '/api/complexes') { try { return json(F(`search-${u.searchParams.get('q')}`)) } catch { return json(EMPTY) } }
    if (p === `/api/complexes/${ids.helio}`) return json(F('profile'))
    if (p === `/api/complexes/${ids.helio}/fair-price`) return json(fair)
    if (p === `/api/complexes/${ids.helio}/trades`) return json(F('trades'))
    if (p.startsWith('/api/regions/')) return json(F('flow'))
    if (p === `/api/complexes/${oids.id}`) return json(F('o-profile'))
    if (p === `/api/complexes/${oids.id}/fair-price`) return json(F('o-fair'))
    if (p === `/api/complexes/${oids.id}/trades`) return json(F('o-trades'))
    if (p === '/api/judgments') return json(JSON.parse(r.request().postData() ?? '{}').complex_id === oids.id ? F('o-judge') : JSON.parse(r.request().postData() ?? '{}').complex_id === gg.id ? F('gg-judge') : judge)
    if (p.startsWith('/api/schools/')) return json(F(p.includes('위례별') ? 'school-wirye' : 'school'))
    if (p.startsWith('/api/ai/')) {
      const body = JSON.parse(r.request().postData() ?? '{}')
      sent.push({ path: p, body })
      if (p === '/api/ai/answer' && body.question === 'why_price' && ai.slowWhy) {
        return new Promise<void>((done) => setTimeout(() => r.fulfill({ json: F(ai.answer ?? 'ai-answer') }).then(done, done), ai.slowWhy))
      }
      if (p === '/api/ai/answer') return json(F(body.question === 'newlywed' ? (ai.newlywed ?? 'ai-newlywed') : (ai.answer ?? 'ai-answer')))
      if (p === '/api/ai/commute') return json(F(ai.commute ?? 'ai-commute'))
      if (p === '/api/ai/ask') return json(ai.ask!.shift())
      if (p === '/api/ai/feedback') return json({ ok: true })
    }
    return r.fulfill({ status: 404, json: { detail: 'not recorded' } })
  })
}

let errors: string[] = []
test.beforeEach(async ({ page }) => {
  errors = []
  sent = []
  asked = []
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', (e) => errors.push(String(e)))
})
test.afterEach(() => { expect(errors, '콘솔 오류 0').toEqual([]) })

const wide = (page: Page) => (page.viewportSize()?.width ?? 0) >= 960

test('첫 화면 → 지역 검색 → 단지 → 층 · 매물 가격 → 결과 카드', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(page.getByRole('heading', { name: T.homeTitle })).toBeVisible()
  await page.getByRole('combobox').fill('송파')
  await page.getByRole('option', { name: /^지역\s*서울 송파구/ }).click()
  const n = map.complexes.filter((c: unknown[]) => c[2] === '송파구').length
  await expect(page.getByText(T.regionCount('송파구', n))).toBeVisible()
  await expect(page.locator('#sort option').first()).toHaveText('세대수 순')
  const row = page.locator('.cx-list a', { hasText: '헬리오시티' })
  const total = won(fair.total)
  await expect(row).toContainText(total)
  await row.click()
  // 같은 단지 값이 목록 · 패널 · 지도 말풍선에서 같다 (설계 1장 실패 조건)
  await expect(page.locator('.summary .big')).toHaveText(total)
  await expect(page.locator('.summary')).toContainText(T.fairOf(ids.area, (F('profile').supply as Record<string, number>)[ids.area]))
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
  await expect(page.locator('.doc tr')).toHaveCount(T.privacyRows.length + T.aiTransferRows.length)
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
  const pick = page.getByRole('combobox', { name: T.area }), areas = F('profile').areas as number[]
  await pick.selectOption(String(areas[0]))
  await pick.selectOption(String(areas[1]))
  await page.getByRole('button', { name: T.close }).click()
  await expect(page).toHaveURL(/#\/$/)
  await expect(page.locator('.panel-right')).toHaveCount(0)
})

test('닫기: 목록에서 연 단지는 목록으로 돌아간다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  await page.locator('.cx-list a', { hasText: '헬리오시티' }).click()
  await page.getByRole('combobox', { name: T.area }).selectOption(String((F('profile').areas as number[])[1]))
  await page.getByRole('button', { name: T.close }).click()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
})

test('첫 화면 카드는 다른 화면을 보고 돌아와도 다시 펴진다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await page.getByRole('combobox').fill('송파')
  await page.getByRole('option', { name: /^지역\s*서울 송파구/ }).click()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples.seoul[0] })).toBeVisible()
  await expect(page.getByRole('link', { name: T.privacyLink })).toBeVisible()
})

// 로고(제값) = 첫 화면 + 서울 전체 지도 (사용자 2026-12-06 "제값 눌렀을 때 홈으로 안 가져")
test('로고를 누르면 첫 화면 카드와 서울 전체(구 말풍선)로 돌아온다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeVisible()   // 단지 패널이 열렸음 (첫 화면 제목도 h1이라 제목으로는 구분 안 됨)
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples.seoul[0], exact: true })).toBeVisible()   // exact: 지도가 서울로 물러나는 동안 같은 이름의 단지 말풍선이 잠깐 남아 있다
  await expect(page.getByLabel(T.legendGu('seoul'))).toBeVisible()   // 구 단계 (휴대폰은 겹치는 구 말풍선을 숨겨 특정 구 이름으로 보면 안 됨)
  await expect(page.locator('.pin', { hasText: '헬리오시티' })).toHaveCount(0)
})

test('첫 화면에서 지도를 확대한 뒤 로고를 누르면 서울 전체로 돌아온다', async ({ page }) => {
  await fake(page)
  test.skip(!wide(page), '휴대폰 흉내에서는 휠 확대가 안 됨 (손가락 확대는 같은 코드 길)')
  await page.goto('/#/')
  let box = { x: 0, y: 0, width: 0, height: 0 }   // 요약이 오면 말풍선을 다시 그려 그 순간에는 자리가 없다
  await expect.poll(async () => { const b = await page.locator('.pin', { hasText: '송파구' }).boundingBox(); if (b) box = b; return !!b }).toBe(true)
  await page.mouse.move(box.x + box.width / 2, box.y - 30)
  for (let i = 0; i < 4; i++) { await page.mouse.wheel(0, -600); await page.waitForTimeout(400) }   // 휠 확대는 주소가 안 바뀜
  await expect(page.getByLabel(T.legendGu('seoul'))).toHaveCount(0)   // 구 단계를 벗어남
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByLabel(T.legendGu('seoul'))).toBeVisible()   // 구 단계 (휴대폰은 겹치는 구 말풍선을 숨겨 특정 구 이름으로 보면 안 됨)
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

// 아래 안내 = 감정평가 아님 한 줄 + 개인정보 링크. 신고 중 안내는 거래 목록 아래, 가격대 뜻은 가격대 그림 아래 (사용자 2026-12-06)
test('아래 안내는 한 줄 · 가격대 뜻과 신고 중 안내는 단지 패널의 그 자리에', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  const foot = page.locator('.home .foot, .foot').first()
  await expect(foot).toContainText(T.footerNotAppraisal)
  await expect(foot.getByRole('link', { name: T.privacyLink })).toBeVisible()
  await expect(page.getByText(T.rangeNote)).toHaveCount(0)
  await expect(page.getByText(T.tradesPending)).toHaveCount(0)
  await expect(page.getByText('매주 반영')).toHaveCount(0)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.drawing')).toContainText(T.rangeNote)
  await expect(page.locator('section', { hasText: T.tradesTitle })).toContainText(T.tradesPending)
})

test('로고: 집 그림 + 제값 글자, 탭 아이콘도 같은 그림', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  const brand = page.getByRole('link', { name: T.brand })
  await expect(brand.locator('svg.logo')).toBeVisible()
  const icon = await page.locator('link[rel="icon"]').getAttribute('href')
  const svg = await (await page.request.get(icon!)).text()
  expect(svg).toContain('#ffc533')   // 노란 호가 점
  expect(svg).not.toContain('#863bff')   // 개발 도구 기본 아이콘(보라 번개)이 아님
})

// 구 · 동 말풍선에 아파트 수 (값은 그 구 · 동 아파트들의 가운데 값 — 몇 곳의 가운데 값인지 보여 준다, 사용자 2026-12-06)
test('구 · 동 말풍선에 몇 곳의 가운데 값인지 보인다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  const top = [...map.gu].sort((a: { n: number }, b: { n: number }) => b.n - a.n)[0] as { gu: string; n: number }   // 단지 수가 가장 많은 구는 늘 보인다(먼저 자리를 잡음)
  const pin = page.locator('.pin', { hasText: top.gu })
  await expect(pin).toContainText(T.pinCount(top.n))
  await expect(pin).toHaveAttribute('aria-label', new RegExp(T.pinCount(top.n)))
  await expect(page.getByLabel(T.legendGu('seoul'))).toContainText(T.legendMedian)
})

// 배정 초등학교: 한 덩어리 글 대신 작은 카드 — 제목 · 학교 이름(누르면 그 학교 배정 단지) · 거리, 아래 작은 글자로 학구도 기준일 (사용자 2026-12-06)
test('단지 패널의 배정 초등학교 카드', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  const cx = F('profile').complex as { assigned_school: string; assigned_school_m: number; school_zone_date: string }
  const card = page.locator('.school-card')
  await expect(card).toContainText(T.schoolTitle)
  await expect(card).toContainText(`${Math.round(cx.assigned_school_m)}m`)
  await expect(card).toContainText(T.schoolNote(cx.school_zone_date))
  await card.getByRole('link', { name: cx.assigned_school }).click()
  await expect(page).toHaveURL(new RegExp(`#/school/${encodeURIComponent(cx.assigned_school)}$`))
})

// 공급 평형 · 주차는 아는 곳만 (사용자 2026-12-07 · 12-16). 모르면 '없음'이라고 쓰지 않고 칸을 뺀다
test('공급 평형과 세대당 주차', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}?area=85`)
  await expect(page.locator('.cx-head')).toContainText('주차 세대당 1.3대')
  await expect(page.locator('#cx-fair')).toContainText('전용 85㎡(33평형 · 실 26평) 예상 거래가')
  const options = page.getByRole('combobox', { name: T.area }).locator('option')
  await expect(options.filter({ hasText: '85㎡' })).toHaveText('85㎡(33평형 · 실 26평)')
  await expect(options.filter({ hasText: '49㎡' })).toHaveText('49㎡(실 15평)')
})

// ---- S4 AI 상담 1단계 (docs/ai-design.md 4장) ----
async function openAi(page: Page, ai: Ai = {}) {
  await fake(page, 'ok', ai)
  await page.goto(`/#/c/${ids.helio}?area=${ids.area}`)
  await page.getByRole('button', { name: T.aiOpen }).click()
  await expect(page.locator('.ai-panel')).toBeVisible()
}
const aiAnswer = F('ai-answer'), aiCommute = F('ai-commute')

test('AI 패널 — 왜 이 가격 답과 근거 칩', async ({ page }) => {
  await openAi(page)
  await page.getByRole('button', { name: T.qWhy }).click()
  await expect(page.locator('.ai-answer')).toContainText(aiAnswer.text)
  for (const c of aiAnswer.chips) await expect(page.locator('.ai-chips')).toContainText(`${c.label} ${c.value}`)
  await expect(page.getByText(T.serverNotice, { exact: true })).toBeVisible()   // AI가 쓴 글이 아니다 — 안내에 'AI 답변'을 쓰지 않고 의견도 받지 않는다
  await expect(page.locator('.votes')).toHaveCount(0)
  const body = sent.find((x) => x.path === '/api/ai/answer')!.body
  expect(body).toMatchObject({ complex_id: ids.helio, area: ids.area, question: 'why_price' })
})

test('한도 소진이면 안내 문구 · 단지 패널 숫자 그대로', async ({ page }) => {
  await openAi(page, { newlywed: 'ai-limit' })
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-panel')).toContainText(T.aiLimit)
  await expect(page.locator('.summary .big')).toHaveText(won(fair.total))
})

test('숫자 검사 실패 안내', async ({ page }) => {
  await openAi(page, { newlywed: 'ai-check-failed' })
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-panel')).toContainText(T.aiFailed)
})

test('통근 카드 · 경로 없음 안내', async ({ page }) => {
  await openAi(page)
  await page.getByRole('button', { name: T.qCommute }).click()
  await page.getByLabel(T.workplaceLabel).fill('판교역')
  await page.getByRole('button', { name: T.workplaceOk }).click()
  await expect(page.locator('.commute')).toContainText(aiCommute.place_name)
  await expect(page.locator('.commute')).toContainText(T.commuteLine(42, 1, 9))
  // 어떻게 가는지 (사용자 2026-12-29): 타는 곳 · 내리는 곳 · 출구까지 차례로
  await expect(page.locator('.steps li')).toHaveText(['걷기 6분', '8호선 8분송파역에서 타서 잠실역에서 내려요 (4정거장)', '신분당선 25분강남역에서 타서 판교역에서 내려요 (6정거장) · 1번 출구', '602번 버스 5분판교역동편에서 타서 회사 앞에서 내려요 (2정거장)', '걷기 3분'])
  await page.locator('.steps li').last().scrollIntoViewIfNeeded()
  await expect(page.locator('.steps li').last()).toBeInViewport({ ratio: 1 })
  expect(sent.find((x) => x.path === '/api/ai/commute')!.body).toEqual({ complex_id: ids.helio, place: '판교역' })
  await page.unroute('**/api/**')
  await fake(page, 'ok', { commute: 'ai-no-route' })
  await page.getByLabel(T.workplaceLabel).fill('송파역')
  await page.getByRole('button', { name: T.workplaceOk }).click()
  await expect(page.locator('.ai-panel')).toContainText(F('ai-no-route').message)
})

test('닫으면 단지 패널로 · 초점 돌아옴', async ({ page }) => {
  await openAi(page)
  await page.locator('.ai-panel').getByRole('button', { name: T.close }).click()
  await expect(page.locator('.ai-panel')).toHaveCount(0)
  await expect(page.getByRole('button', { name: T.aiOpen })).toBeFocused()
})

test('근거 칩 → 단지 패널 그 칸', async ({ page }) => {
  await openAi(page)
  await page.getByRole('button', { name: T.qWhy }).click()
  await page.locator('.ai-chips').getByRole('button', { name: /같은 평형 최근 거래/ }).click()
  await expect(page.locator('.ai-panel')).toHaveCount(0)
  await expect(page.locator('#cx-trades')).toBeInViewport()
})

test('직장 넣고 B → B 답 아래 통근 카드 · B 요청 본문에 직장 없음', async ({ page }) => {
  await openAi(page)
  await page.getByRole('button', { name: T.qCommute }).click()
  await page.getByLabel(T.workplaceLabel).fill('판교역')
  await page.getByRole('button', { name: T.workplaceOk }).click()
  await expect(page.locator('.commute')).toBeVisible()
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-answer')).toContainText(F('ai-newlywed').text)
  await expect(page.locator('.ai-answer ~ .commute')).toContainText(aiCommute.place_name)
  await expect(page.locator('.votes')).toHaveCount(0)
  await expect(page.getByText(T.serverNotice, { exact: true })).toBeVisible()
  const b = sent.find((x) => x.path === '/api/ai/answer' && x.body.question === 'newlywed')!.body
  expect(JSON.stringify(b)).not.toContain('판교')
})

test('좋아요를 누르면 feedback 요청 한 번', async ({ page }) => {
  await openAi(page, { newlywed: 'ai-written' })   // AI가 쓴 답(answer_id 있음)에만 의견 버튼이 있다
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.getByText(T.aiNotice)).toBeVisible()
  await page.getByRole('button', { name: T.voteUp }).click()
  await expect(page.getByText(T.voteThanks)).toBeVisible()
  await expect(page.getByRole('button', { name: T.voteUp })).toHaveCount(0)   // 한 번 누르면 버튼이 사라져 두 번 보내지 않는다
  expect(sent.filter((x) => x.path === '/api/ai/feedback')).toEqual([{ path: '/api/ai/feedback', body: { answer_id: F('ai-written').answer_id, vote: 1 } }])
})

test('질문을 빨리 바꾸면 늦게 온 앞 질문 답이 화면을 덮지 않는다', async ({ page }) => {
  await openAi(page, { slowWhy: 1500 })
  await page.getByRole('button', { name: T.qWhy }).click()
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-answer')).toContainText(F('ai-newlywed').text)
  await page.waitForTimeout(2000)   // 늦은 A 응답이 도착한 뒤
  await expect(page.locator('.ai-answer')).toContainText(F('ai-newlywed').text)
  await expect(page.getByRole('button', { name: T.qNewlywed })).toHaveClass(/on/)
})

// ---- 창 배치 (사용자 2026-12-16 "짤려서 나와": AI 창이 스크롤되는 단지 창 안에 있어 함께 밀리고 잘렸다. 보이는지만 보던 테스트가 놓침) ----
test('AI 창은 잘리지 않고 화면을 채우며 질문 버튼 · 닫기가 늘 보인다', async ({ page }) => {
  await openAi(page)
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-answer')).toBeVisible()
  const { width, height } = page.viewportSize()!
  const box = (await page.locator('.ai-panel').boundingBox())!
  if (width < 960) expect(box).toEqual({ x: 0, y: 0, width, height })
  else expect([box.x + box.width, box.y + box.height]).toEqual([width - 12, height - 12])
  await page.locator('.ai-panel .ai-notice').scrollIntoViewIfNeeded()   // 끝까지 내려도
  for (const name of [T.close, T.qWhy, T.qNewlywed, T.qCommute]) await expect(page.locator('.ai-panel').getByRole('button', { name })).toBeInViewport({ ratio: 1 })
  await expect(page.locator('.ai-notice')).toBeInViewport({ ratio: 1 })
})

test('단지 창: 끝까지 내려도 닫기 · 가격 비교 · AI 버튼이 보인다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeVisible()
  const bar = [T.close, T.aiOpen, T.judgeOpen]
  for (const name of bar) await expect(page.getByRole('button', { name, exact: true })).toBeInViewport({ ratio: 1 })
  await page.locator('#cx-similar').scrollIntoViewIfNeeded()
  for (const name of bar) await expect(page.getByRole('button', { name, exact: true })).toBeInViewport({ ratio: 1 })
  await page.getByRole('button', { name: T.judgeOpen, exact: true }).click()
  await expect(page.locator('#cx-judge h2')).toBeInViewport({ ratio: 1 })
})

test('휴대폰: 손잡이로 창을 키우고 줄인다', async ({ page }) => {
  test.skip(page.viewportSize()!.width >= 960, '넓은 화면에는 손잡이가 없다')
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeVisible()
  const h = async () => (await page.locator('.panel-right').boundingBox())!.height
  const half = await h()
  await page.getByRole('button', { name: T.sheetGrow }).click()
  await expect.poll(h).toBeGreaterThan(half + 100)
  await page.getByRole('button', { name: T.sheetShrink }).click()
  await expect.poll(h).toBeLessThan(half + 2)
  const g = (await page.getByRole('button', { name: T.sheetGrow }).boundingBox())!
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2); await page.mouse.down(); await page.mouse.move(g.x + g.width / 2, g.y - 150, { steps: 5 }); await page.mouse.up()
  await expect.poll(h).toBeGreaterThan(half + 100)
})

test('AI 창에서 뒤로 가기는 AI 창만 닫는다', async ({ page }) => {
  await openAi(page)
  await page.goBack()
  await expect(page.locator('.ai-panel')).toHaveCount(0)
  await expect(page.locator('.summary .big')).toBeVisible()
})

test('단지 창을 열면 바로 예상 거래가가 보인다 (배정 초등학교 칸은 그 아래)', async ({ page }) => {
  const { width } = page.viewportSize()!
  if (width < 960) await page.setViewportSize({ width, height: 664 })   // 주소 막대가 있는 실제 휴대폰 높이
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeInViewport({ ratio: 1 })
  const bar = (await page.locator('.panel-right .panel-foot').boundingBox())!, price = (await page.locator('.summary .big').boundingBox())!
  expect(price.y + price.height).toBeLessThanOrEqual(bar.y)
  expect((await page.locator('#cx-school').boundingBox())!.y).toBeGreaterThan(price.y)
  await expect(page.getByRole('combobox', { name: T.area })).toBeInViewport({ ratio: 1 })   // 평형이 많아도 고르는 칸이 보인다
})

// ---- 자유 질문 (ai-design 4-5, 사용자 2026-12-16) ----
const said = (text: string, left: number) => ({ text, left, version: '2026-12', base_date: '2026-12-04' })
const typeAsk = async (page: Page, q: string) => { await page.getByLabel(T.askLabel, { exact: true }).fill(q); await page.getByRole('button', { name: T.askSend, exact: true }).click() }
const asks = () => sent.filter((x) => x.path === '/api/ai/ask').map((x) => x.body)

test('질문 칸은 AI 창을 열자마자 · 답을 본 뒤에도 보인다', async ({ page }) => {
  await openAi(page)
  await expect(page.getByLabel(T.askLabel, { exact: true })).toBeInViewport({ ratio: 1 })
  await page.getByRole('button', { name: T.qNewlywed }).click()
  await expect(page.locator('.ai-answer')).toBeVisible()
  await expect(page.getByLabel(T.askLabel, { exact: true })).toBeInViewport({ ratio: 1 })
})

test('자유 질문: 바로 보내고 답을 받는다 · 어디로 가는지 칸 아래에 늘 적혀 있다', async ({ page }) => {
  await openAi(page, { ask: [said('첫 답입니다.', 2), said('둘째 답입니다.', 1)] })
  await expect(page.locator('.ask-note')).toBeInViewport({ ratio: 1 })
  await expect(page.locator('.ask-note')).toContainText('Anthropic')
  await typeAsk(page, '요즘 동네 분위기는 어때요?')
  await expect(page.locator('.ai-answer')).toHaveText('첫 답입니다.')
  await expect(page.locator('.ai-panel')).toContainText(T.askLeft(2))
  await expect(page.locator('.ai-notice')).toHaveText(T.aiNotice)
  await typeAsk(page, '정책은요?')
  await expect(page.locator('.ai-answer').nth(1)).toHaveText('둘째 답입니다.')
  expect(asks()[0]).toMatchObject({ complex_id: ids.helio, area: ids.area, question: '요즘 동네 분위기는 어때요?', history: [] })
  expect(asks()[1]).toMatchObject({ question: '정책은요?', history: [{ q: '요즘 동네 분위기는 어때요?', a: '첫 답입니다.' }] })
  expect(await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage))).not.toContain('분위기')   // 브라우저에도 남기지 않는다
})

test('개인정보 안내에 AI로 보내는 글의 다섯 가지가 있다 (개인정보 보호법 제28조의8 제2항)', async ({ page }) => {
  await fake(page)
  await page.goto('/#/privacy')
  for (const [k, v] of T.aiTransferRows) { await expect(page.getByRole('rowheader', { name: k, exact: true })).toBeVisible(); await expect(page.locator('.doc')).toContainText(v) }
})

test('자유 질문: 다 쓰면 칸이 닫히고 버튼은 계속 쓸 수 있다 · 버려진 답은 안내', async ({ page }) => {
  await openAi(page, { ask: [{ fallback: 'check_failed', left: 1 }, said('마지막 답입니다.', 0)] })
  await typeAsk(page, '질문 하나')
  await expect(page.locator('.ai-panel')).toContainText(T.askFailed)
  await typeAsk(page, '질문 둘')
  await expect(page.locator('.ai-answer')).toHaveText('마지막 답입니다.')
  expect(asks()[1].history).toEqual([])   // 버려진 답은 대화로 넘기지 않는다
  await expect(page.locator('.ai-panel')).toContainText(T.askDone)
  await expect(page.getByLabel(T.askLabel, { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: T.qWhy }).click()
  await expect(page.locator('.ai-answer')).toHaveText(aiAnswer.text)
})

test('오피스텔: 단추로 지도 · 목록이 바뀌고 건물 패널에는 아파트 전용 칸이 없다 · 뒤로 가기로 아파트', async ({ page }) => {
  await fake(page)
  await page.goto('/#/region/송파구')
  const apt = page.getByRole('button', { name: T.kinds.apartment, exact: true }), otel = page.getByRole('button', { name: T.kinds.officetel, exact: true })
  await expect(apt).toHaveAttribute('aria-pressed', 'true')
  await otel.click()
  await expect(otel).toHaveAttribute('aria-pressed', 'true')
  await expect(page).toHaveURL(/kind=officetel/)
  const omap = F('o-map'), n = omap.complexes.length
  await expect(page.getByText(T.regionCount('송파구', n, 'officetel'))).toBeVisible()
  await expect(page.locator('#sort option').first()).toHaveText('실 수 순')
  await expect(page.locator('.topbar')).toContainText(T.topScope(omap.base_date, 'officetel'))
  const row = page.locator('.cx-list a', { hasText: oids.name }).first()
  await expect(row).toContainText(T.unit.officetel)
  await row.click()
  await expect(page.locator('.summary .big')).toHaveText(won(F('o-fair').total))
  await expect(page.locator('#cx-school')).toHaveCount(0)
  await expect(page.locator('#cx-flow')).toHaveCount(0)
  await expect(page.getByRole('button', { name: T.aiOpen })).toHaveCount(0)
  await expect(page.locator('#cx-similar li')).toHaveCount(5)
  await expect(page.locator('#cx-similar')).toContainText(T.similarTitleO)
  await expect(otel).toHaveAttribute('aria-pressed', 'true')
  await page.locator('#j-floor').selectOption(String(oids.floor))
  await page.locator('#j-ask').fill(String(F('o-judge').asking_price))
  await page.getByRole('button', { name: T.judge, exact: true }).click()
  await expect(page.locator('.result h3')).toHaveText(JUDGMENT[F('o-judge').judgment].label)
  await expect(page.locator('.explain li')).toHaveCount(3)   // 지수 줄 없이
  await page.goBack()
  await page.goBack()
  await expect(apt).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText(T.regionCount('송파구', map.complexes.filter((c: unknown[]) => c[2] === '송파구').length))).toBeVisible()
})

test('검색: 오피스텔 건물을 고르면 오피스텔 지도로', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await page.getByRole('combobox').fill(oids.name)
  await page.getByRole('option', { name: new RegExp(`^${T.kinds.officetel}\\s*${oids.name}`) }).click()
  await expect(page.getByRole('button', { name: T.kinds.officetel, exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.cx-head')).toContainText(T.unit.officetel)
})

// 면적이 많으면 목록 상자, 적으면 단추 — 옆으로 넘기지 않는다 (사용자 2026-12-22)
test('면적이 많으면 목록 상자에서 고른다', async ({ page }) => {
  await fake(page)
  const p = F('o-profile'), areas = p.areas as number[]
  await page.goto(`/#/c/${oids.id}`)
  const pick = page.getByRole('combobox', { name: T.area })
  await expect(pick.locator('option')).toHaveCount(areas.length)
  await expect(pick).toHaveValue(String(p.default_area))
  await expect(page.locator('.chips.areas')).toHaveCount(0)
  const other = areas.find((x) => x !== p.default_area)!
  await pick.selectOption(String(other))
  await expect(page).toHaveURL(new RegExp(`area=${other}`))
  if (wide(page)) expect((await page.locator('.summary .big').boundingBox())!.y).toBeLessThan(400)
})

test('면적이 적으면 단추 · 옆으로 밀리지 않고 줄을 바꾼다', async ({ page }) => {
  await fake(page)
  const p = F('profile'), few = (p.areas as number[]).slice(0, 4)
  await page.route(`**/api/complexes/${ids.helio}`, (r) => r.fulfill({ json: { ...p, areas: few, default_area: few[0] } }))
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.chips.areas .chip')).toHaveCount(4)
  expect(await page.locator('.chips.areas').evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true)
  await expect(page.getByRole('combobox', { name: T.area })).toHaveCount(0)
})

// ---- 경기 · 인천 (설계 2026-12-29-capital-screens): 지역 단추 · 이어진 지도 ----
const areaButton = (page: Page, a: keyof typeof T.areas) => page.getByRole('group', { name: T.areaToggle }).getByRole('button', { name: T.areas[a], exact: true })
const search = async (page: Page, q: string, option: RegExp) => { await page.getByRole('combobox').first().fill(q); await page.getByRole('option', { name: option }).first().click() }
// 지도 가운데에서 휠로 확대 (휴대폰 흉내에서는 안 됨)
async function zoomAt(page: Page, x: number, y: number, times: number) {
  await page.mouse.move(x, y)
  for (let i = 0; i < times; i++) { await page.mouse.wheel(0, -600); await page.waitForTimeout(400) }
}

test('지역 단추로 경기를 고르면 위 막대 · 예시 · 색 기준이 경기로 바뀐다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(areaButton(page, 'seoul')).toHaveAttribute('aria-pressed', 'true')
  await areaButton(page, 'gyeonggi').click()
  await expect(page).toHaveURL(/#\/\?area=gyeonggi$/)
  await expect(areaButton(page, 'gyeonggi')).toHaveAttribute('aria-pressed', 'true')
  if (wide(page)) await expect(page.locator('.topbar')).toContainText(T.topScope(ggMap.base_date, 'apartment', GG))
  for (const e of T.examples.gyeonggi) await expect(page.getByRole('button', { name: e, exact: true })).toBeVisible()
  await expect(page.locator('.legend')).toContainText(T.legendArea(GG))
  await expect(page.locator('.pin[aria-label^="용인시,"]')).toBeVisible()   // 시 · 군 하나씩
  await expect(page.locator('.pin', { hasText: '기흥구' })).toHaveCount(0)
  await page.goBack()
  await expect(areaButton(page, 'seoul')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.legend')).toContainText(T.legendArea('seoul'))
})

test('다른 지역 단지를 검색해 열고 닫으면 그 지역에 남는다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  await search(page, '위례', new RegExp(`${gg.name}.*경기 ${gg.gu}`))
  await expect(page.locator('.summary .big')).toHaveText(won(F('gg-fair').total))
  await expect(areaButton(page, 'gyeonggi')).toHaveAttribute('aria-pressed', 'true')
  if (wide(page)) await expect(page.locator('.pin.on')).toBeVisible()
  await page.getByRole('button', { name: T.close }).click()
  await expect(page).toHaveURL(/#\/\?area=gyeonggi$/)
  await expect(areaButton(page, 'gyeonggi')).toHaveAttribute('aria-pressed', 'true')
})

test('단지 주소로 바로 들어오면 그 단지의 지역 · 서울 지도를 헛되이 받지 않는다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${gg.id}`)
  await expect(page.locator('.summary .big')).toHaveText(won(F('gg-fair').total))
  await expect(areaButton(page, 'gyeonggi')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.pin').first()).toBeVisible()
  await page.getByRole('button', { name: T.close }).click()
  await expect(page).toHaveURL(/#\/\?area=gyeonggi$/)
  expect(asked.find((x) => x.startsWith('/api/map?'))).toContain('area=gyeonggi')
})

test('위례에서는 두 지역 단지가 함께 보이고, 옆 지역 단지를 눌러도 고른 지역은 그대로다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${gg.id}`)
  await expect(page.locator('.pin.on')).toBeVisible()
  await areaButton(page, 'seoul').click()
  await expect(page.locator('.pin', { hasText: '송파구' })).toHaveCount(1)
  await page.goto(`/#/school/${encodeURIComponent('서울위례별초등학교')}`)   // 위례 서울 쪽으로 지도를 옮긴다
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await expect.poll(() => asked.some((x) => x.startsWith('/api/map?') && x.includes('area=gyeonggi'))).toBe(true)
  test.skip(!wide(page), '휴대폰은 아래 시트가 남은 지도를 가려 옆 지역 말풍선을 누를 자리가 없다')
  const ids2 = new Set(ggMap.complexes.map((c: unknown[]) => c[1]))
  const shown = () => page.locator('.pin.complex').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')!.split(',')[0]))
  await expect.poll(async () => (await shown()).some((n) => ids2.has(n))).toBe(true)
  const names = await shown()
  expect(names.some((n) => !ids2.has(n))).toBe(true)   // 서울 단지도 함께
  await page.locator(`.pin[aria-label^="${names.find((n) => ids2.has(n))},"]`).first().click()
  await expect(page.locator('.summary .big')).toHaveText(won(F('gg-fair').total))
  await expect(areaButton(page, 'seoul')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.legend')).toContainText(T.legendArea('seoul'))
})

test('옆 지역 자료를 못 받아도 고른 지역은 그대로다', async ({ page }) => {
  await fake(page, 'ok', {}, { ggMap: 500 })
  await page.goto(`/#/school/${encodeURIComponent('서울위례별초등학교')}`)
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await expect.poll(() => asked.some((x) => x.startsWith('/api/map?') && x.includes('area=gyeonggi'))).toBe(true)
  if (wide(page)) await expect(page.locator('.pin').first()).toBeVisible()
  await expect(page.locator('.map-error')).toHaveCount(0)
  errors = errors.filter((e) => !e.includes('500'))   // 일부러 낸 오류
})

test('서울 첫 화면에서는 경기 · 인천 단지 자료를 받지 않는다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(page.locator('.pin', { hasText: '송파구' }).or(page.locator('.pin').first()).first()).toBeVisible()
  await page.waitForTimeout(1000)
  expect(asked.filter((x) => x.startsWith('/api/map?'))).toEqual(['/api/map?kind=apartment&area=seoul'])
})

test('용인시 말풍선 → 3개 구를 합친 목록, 서울 말풍선 → 서울', async ({ page }) => {
  await fake(page)
  await page.goto('/#/?area=gyeonggi')
  await page.locator('.home').evaluate((e) => { (e as HTMLElement).style.display = 'none' })   // 첫 화면 카드가 말풍선을 가린다 (실제로는 끌면 접힌다)
  await page.locator('.pin[aria-label^="용인시,"]').click()
  await expect(page).toHaveURL(new RegExp(`#/region/${encodeURIComponent('용인시')}\\?area=gyeonggi$`))
  const n = ggMap.complexes.filter((c: unknown[]) => String(c[2]).startsWith('용인시 ')).length
  expect(n).toBeGreaterThan(0)
  await expect(page.getByText(T.regionCount('경기 용인시', n))).toBeVisible()
  await expect(page.locator('.sum')).toContainText(T.regionMedian(won(summary.cities.find((c: { city: string }) => c.city === '용인시').value)))
  await page.goto('/#/?area=gyeonggi')
  await page.locator('.home').evaluate((e) => { (e as HTMLElement).style.display = 'none' })
  const seoul = page.locator('.pin[aria-label^="서울,"]')
  await expect(seoul).toBeInViewport({ ratio: 1 })   // 지도가 경기 전체로 물러난 뒤
  await seoul.click()
  await expect(areaButton(page, 'seoul')).toHaveAttribute('aria-pressed', 'true')
})

test('휴대폰 첫 화면: 고른 지역이 검색 카드 아래에 보인다', async ({ page }) => {
  test.skip(wide(page), '넓은 화면은 카드가 가운데 일부만 가린다')
  await fake(page)
  await page.goto('/#/')
  await expect(page.locator('.pin').first()).toBeVisible()
  await page.waitForTimeout(800)
  const card = (await page.locator('.home').boundingBox())!
  const seoul = new Set(map.gu.map((g: { gu: string }) => g.gu))
  const below = await page.locator('.pin').evaluateAll((els, top) => els.filter((e) => { const r = e.getBoundingClientRect(); return r.top > top && r.bottom < innerHeight && r.left >= 0 && r.right <= innerWidth }).map((e) => e.getAttribute('aria-label')!.split(',')[0]), card.y + card.height)
  expect(below.filter((n) => seoul.has(n)).length).toBeGreaterThan(below.filter((n) => !seoul.has(n)).length)
})

test('검색 결과에 시도 이름이 붙고 수원시로도 찾는다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await page.getByRole('combobox').fill('수원')
  await expect(page.getByRole('option').first()).toHaveText(/경기 수원시$/)
  await page.getByRole('option').first().click()
  await expect(page).toHaveURL(new RegExp(`#/region/${encodeURIComponent('수원시')}\\?area=gyeonggi$`))
  expect(asked.some((x) => x.startsWith('/api/complexes?') && x.includes('area=seoul'))).toBe(true)   // 지금 지역을 먼저 달라고
})

test('경기 단지 패널: 배정 학교 · 4주 집값 · 정책은 있고 서울 전체 탭은 없다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${gg.id}?area=${gg.area}`)
  const p = F('gg-profile'), w = F('gg-flow').weeks[0]
  await expect(page.locator('.cx-head')).toContainText(`경기 ${gg.gu}`)
  await expect(page.locator('#cx-school')).toContainText(`${Math.round(p.complex.assigned_school_m)}m`)
  await expect(page.locator('#cx-flow')).toContainText(T.flowRank(w.rank_4w, w.rank_of, GG))
  await page.locator('#cx-flow').getByRole('button').click()
  await expect(page.locator('#cx-flow .list')).toContainText('토지거래허가구역 연장')
  await expect(page.locator('#cx-similar li')).toHaveCount(p.similar.same_gu.length)
  await expect(page.getByRole('tab')).toHaveCount(0)
  for (const s of ['서울 전체', '서울 전역', '서울 25개 구']) await expect(page.locator('.panel-right')).not.toContainText(s)
  await page.locator('#j-floor').selectOption(String(gg.floor))
  await page.locator('#j-ask').fill(String(F('gg-judge').asking_price))
  await page.getByRole('button', { name: T.judge, exact: true }).click()
  await expect(page.locator('.explain li')).toHaveCount(4)
  await expect(page.locator('.explain')).toContainText(`그 뒤 ${gg.gu} 집값 변화`)
})

test('경기 단지 AI 창: 가격 이유 · 신혼부부 · 직장까지는 되고 자유 질문 칸은 없다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${gg.id}?area=${gg.area}`)
  await page.getByRole('button', { name: T.aiOpen }).click()
  for (const q of [T.qWhy, T.qNewlywed, T.qCommute]) await expect(page.locator('.ai-panel').getByRole('button', { name: q })).toBeVisible()
  await expect(page.getByLabel(T.askLabel, { exact: true })).toHaveCount(0)
  await expect(page.locator('.ai-panel')).not.toContainText('Anthropic')
  await page.getByRole('button', { name: T.qWhy }).click()
  await expect(page.locator('.ai-answer')).toBeVisible()
})

test('지수가 없는 군은 4주 집값 줄이 없고 정책만 있다 · 대신 쓴 시도 지수를 적는다', async ({ page }) => {
  await fake(page)
  const p = F('gg-profile'), j = F('gg-judge')
  await page.route(`**/api/complexes/${gg.id}`, (r) => r.fulfill({ json: { ...p, complex: { ...p.complex, gu: '양평군', index_region: '경기' } } }))
  await page.route('**/api/judgments', (r) => r.fulfill({ json: { ...j, explain: { ...j.explain, index_region: '경기' } } }))
  await page.goto(`/#/c/${gg.id}?area=${gg.area}`)
  await expect(page.locator('#cx-flow h2')).toHaveText(T.policyTitle)
  await expect(page.locator('#cx-flow')).not.toContainText('4주')
  await page.locator('#j-floor').selectOption(String(gg.floor))
  await page.locator('#j-ask').fill(String(j.asking_price))
  await page.getByRole('button', { name: T.judge, exact: true }).click()
  await expect(page.locator('.explain')).toContainText('그 뒤 경기 집값 변화')
})

test('좌표를 모르는 배정 학교는 링크가 아니다', async ({ page }) => {
  await fake(page)
  const p = F('gg-profile')
  await page.route(`**/api/complexes/${gg.id}`, (r) => r.fulfill({ json: { ...p, complex: { ...p.complex, assigned_school: '있는초등학교 · 서울없는초등학교', linked_schools: ['있는초등학교'] } } }))
  await page.goto(`/#/c/${gg.id}`)
  await expect(page.locator('.school-name')).toContainText('서울없는초등학교')
  await expect(page.locator('.school-name a')).toHaveText(['있는초등학교'])
  await expect(page.locator('.school-name a')).toHaveAttribute('href', /area=gyeonggi$/)
})

test('경기 · 인천 판이 없으면 지역 단추가 없고 지금까지와 같다', async ({ page }) => {
  await fake(page, 'ok', {}, { summary: 'seoul' })
  await page.goto('/#/')
  await expect(page.locator('.pin').first()).toBeVisible()
  await expect(page.getByRole('group', { name: T.areaToggle })).toHaveCount(0)
  await expect(page.locator('.legend')).not.toContainText('색 기준')
  await page.getByRole('combobox').fill('송파')
  await expect(page.getByRole('option', { name: /^지역\s*송파구/ })).toBeVisible()
  expect(asked.find((x) => x.startsWith('/api/complexes?'))).not.toContain('area=')
})

test('요약이 404여도(예전 서버) 서울 화면이 그대로다', async ({ page }) => {
  await fake(page, 'ok', {}, { summary: 404 })
  await page.goto('/#/')
  await expect(page.locator('.pin').first()).toBeVisible()
  await expect(page.getByRole('group', { name: T.areaToggle })).toHaveCount(0)
  await expect(page.getByRole('group', { name: T.kindToggle }).getByRole('button')).toHaveCount(2)
  errors = errors.filter((e) => !e.includes('404'))
})

test('위 막대는 한 줄이고 옆으로 넘치지 않는다 · 밝기를 바꿀 수 있다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/')
  await expect(areaButton(page, 'incheon')).toBeVisible()
  for (const w of wide(page) ? [1280, 960] : [390, 360]) {
    await page.setViewportSize({ width: w, height: 800 })
    const box = await page.locator('.topbar').evaluate((e) => ({ over: e.scrollWidth - e.clientWidth, h: e.clientHeight, tops: [...e.children].filter((c) => c.getBoundingClientRect().width).map((c) => Math.round(c.getBoundingClientRect().top + c.getBoundingClientRect().height / 2)) }))
    expect(box.over, `폭 ${w}`).toBeLessThanOrEqual(0)
    expect(Math.max(...box.tops) - Math.min(...box.tops), `폭 ${w} 한 줄`).toBeLessThanOrEqual(3)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
  const before = await page.locator('html').getAttribute('data-theme')
  await page.getByRole('button', { name: T.themeToggle }).click()
  await expect(page.locator('html')).not.toHaveAttribute('data-theme', before!)
})

test('경기 첫 화면에서도 말풍선끼리 겹치지 않는다', async ({ page }) => {
  await fake(page)
  await page.goto('/#/?area=gyeonggi')
  await expect(page.locator('.pin').first()).toBeVisible()
  const far = await overlaps(page)
  expect(far.bad).toEqual([])
  expect(far.n).toBeGreaterThan(8)
  if (!wide(page)) return
  await zoomAt(page, 640, 560, 2)
  expect((await overlaps(page)).bad).toEqual([])
})

test('목록 위 고르는 칸 둘이 패널 안에 다 보인다', async ({ page }) => {
  await fake(page); await page.goto('/#/region/송파구')
  const row = await page.locator('.filters').boundingBox(); const sort = await page.locator('#sort').boundingBox()
  expect(sort!.x + sort!.width).toBeLessThanOrEqual(row!.x + row!.width + 1)
  expect(sort!.x + sort!.width).toBeLessThanOrEqual(page.viewportSize()!.width)
})

test('단지를 처음에 못 받았다가 다시 받으면 지도도 그 단지로 간다', async ({ page }) => {
  await fake(page)
  let down = true
  await page.route(new RegExp(`/api/complexes/${gg.id}(\\?|$)`), (r) => (down ? r.fulfill({ status: 500, json: {} }) : r.fallback()))
  await page.goto(`/#/c/${gg.id}`)
  await expect(page.locator('.pin').first()).toBeAttached()   // 못 받으면 뒤의 지도는 서울
  down = false
  await page.locator('.panel-right').getByRole('button', { name: T.retry }).click()
  await expect(page.locator('.summary .big')).toHaveText(won(F('gg-fair').total))
  await expect(page.locator('.pin.on')).toBeAttached()
  errors = errors.filter((e) => !e.includes('500'))   // 일부러 낸 오류
})

test('고른 지역 지도를 못 받으면 앞 지역 말풍선이 남아 있지 않다', async ({ page }) => {
  await fake(page, 'ok', {}, { ggMap: 500 })
  await page.goto('/#/')
  await expect(page.locator('.pin').first()).toBeAttached()
  await areaButton(page, 'gyeonggi').click()
  await expect(page.locator('.map-error')).toBeVisible()
  await expect(page.locator('.pin')).toHaveCount(0)
  errors = errors.filter((e) => !e.includes('500'))   // 일부러 낸 오류
})

test('판이 없는 지역의 주소로 들어오면 서울 첫 화면으로 간다', async ({ page }) => {
  await fake(page, 'ok', {}, { summary: 'seoul', ggMap: 500 })
  await page.goto('/#/?area=gyeonggi')
  await expect(page.locator('.pin').first()).toBeAttached()
  await expect(page).toHaveURL(/#\/$/)
  await expect(page.locator('.map-error')).toHaveCount(0)
  errors = errors.filter((e) => !e.includes('500'))   // 일부러 낸 오류
})

test('지역 화면에서 자료가 늦게 와도 사용자가 끈 지도를 되돌리지 않는다', async ({ page }) => {
  test.skip(!wide(page), '좁은 화면은 시트가 지도를 덮는다')
  await fake(page)
  let release = () => {}
  const held = new Promise<void>((r) => { release = r })
  await page.route('**/api/map?*', async (r) => { await held; await r.fallback() })
  await page.goto('/#/region/' + encodeURIComponent('송파구'))
  const line = page.locator('.focus-line')
  await expect(line).toBeAttached()
  await page.waitForTimeout(700)   // 지역으로 옮겨 가는 움직임이 끝나게
  await page.mouse.move(900, 400); await page.mouse.down(); await page.mouse.move(700, 550, { steps: 8 }); await page.mouse.up()
  await page.waitForTimeout(700)
  const before = (await line.boundingBox())!
  release()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await page.waitForTimeout(700)
  const after = (await line.boundingBox())!
  expect(Math.abs(after.x - before.x) + Math.abs(after.y - before.y)).toBeLessThan(3)
})
