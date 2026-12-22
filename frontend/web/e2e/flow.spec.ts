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
const EMPTY = { items: [], regions: [], schools: [] }

type Ai = { ask?: object[]; answer?: string; newlywed?: string; commute?: string; slowWhy?: number }
let sent: { path: string; body: Record<string, unknown> }[] = []   // AI 요청 본문 (직장이 B 요청에 섞이지 않는지 보려고)

async function fake(page: Page, tiles: 'ok' | 'fail' = 'ok', ai: Ai = {}) {
  await page.route('https://api.vworld.kr/**', (r) => (tiles === 'ok' ? r.fulfill({ body: PNG, contentType: 'image/png' }) : r.abort()))
  await page.route('**/api/**', (r) => {
    const u = new URL(r.request().url())
    const p = decodeURIComponent(u.pathname)
    const json = (b: unknown) => r.fulfill({ json: b })
    if (p === '/api/meta') return json(F(u.searchParams.get('kind') === 'officetel' ? 'o-meta' : 'meta'))
    if (p === '/api/map') return json(u.searchParams.get('kind') === 'officetel' ? F('o-map') : map)
    if (p === '/api/complexes') { try { return json(F(`search-${u.searchParams.get('q')}`)) } catch { return json(EMPTY) } }
    if (p === `/api/complexes/${ids.helio}`) return json(F('profile'))
    if (p === `/api/complexes/${ids.helio}/fair-price`) return json(fair)
    if (p === `/api/complexes/${ids.helio}/trades`) return json(F('trades'))
    if (p.startsWith('/api/regions/')) return json(F('flow'))
    if (p === `/api/complexes/${oids.id}`) return json(F('o-profile'))
    if (p === `/api/complexes/${oids.id}/fair-price`) return json(F('o-fair'))
    if (p === `/api/complexes/${oids.id}/trades`) return json(F('o-trades'))
    if (p === '/api/judgments') return json(JSON.parse(r.request().postData() ?? '{}').complex_id === oids.id ? F('o-judge') : judge)
    if (p.startsWith('/api/schools/')) return json(F('school'))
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
  await page.getByRole('option', { name: /^지역\s*송파구/ }).click()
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
  await page.getByRole('option', { name: /^지역\s*송파구/ }).click()
  await expect(page.locator('.cx-list a').first()).toBeVisible()
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples[0] })).toBeVisible()
  await expect(page.getByRole('link', { name: T.privacyLink })).toBeVisible()
})

// 로고(제값) = 첫 화면 + 서울 전체 지도 (사용자 2026-12-06 "제값 눌렀을 때 홈으로 안 가져")
test('로고를 누르면 첫 화면 카드와 서울 전체(구 말풍선)로 돌아온다', async ({ page }) => {
  await fake(page)
  await page.goto(`/#/c/${ids.helio}`)
  await expect(page.locator('.summary .big')).toBeVisible()   // 단지 패널이 열렸음 (첫 화면 제목도 h1이라 제목으로는 구분 안 됨)
  await page.getByRole('link', { name: T.brand }).click()
  await expect(page.getByRole('button', { name: T.examples[0], exact: true })).toBeVisible()   // exact: 지도가 서울로 물러나는 동안 같은 이름의 단지 말풍선이 잠깐 남아 있다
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
  await expect(page.getByLabel(T.legend.gu)).toContainText(T.legendMedian)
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
