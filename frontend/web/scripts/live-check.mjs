// 켜져 있는 서비스를 실제 브라우저로 한 바퀴 (휴대폰 크기). 사용: node scripts/live-check.mjs <주소> <화면 저장 폴더>
// 첫 화면 → 검색 → 단지 → 층 · 가격 비교 → "왜 이 가격이에요?". 유료 AI 호출 없음. 가격 비교 기록이 1건 남는다
import { chromium } from 'playwright'

const [U, out] = process.argv.slice(2)
const b = await chromium.launch()
const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage()
let step = '첫 화면'
const n = {}, bad = []
p.on('response', (r) => {
  const u = new URL(r.url()), kind = u.origin !== new URL(U).origin ? u.host : u.pathname.startsWith('/api') ? 'api' : '정적'
  n[step] ??= {}; n[step][kind] = (n[step][kind] ?? 0) + 1
  if (r.status() >= 400) bad.push(`${r.status()} ${u.host}${u.pathname.slice(0, 60)}`)
})
p.on('console', (m) => { if (m.type() === 'error') bad.push('콘솔 ' + m.text().slice(0, 160)) })
p.on('pageerror', (e) => bad.push('예외 ' + e.message.slice(0, 160)))
const shot = async (name) => { await p.waitForTimeout(2500); await p.screenshot({ path: `${out}/${name}.png` }) }

await p.goto(U); await shot('1-home')
step = '검색'
await p.getByRole('combobox').fill('헬리오시티')
await p.getByRole('option', { name: /헬리오시티/ }).first().click()
step = '단지'
await p.locator('.summary .big').waitFor(); await shot('2-complex')
step = '가격 비교'
await p.locator('#j-floor').selectOption('18'); await p.locator('#j-ask').fill('30억')
await p.getByRole('button', { name: '비교하기', exact: true }).click()
const result = await p.locator('.result h3').innerText(); await p.locator('.result').scrollIntoViewIfNeeded(); await shot('3-judge')
step = 'AI'
await p.getByRole('button', { name: /AI에게 물어보기/ }).first().click()
await p.getByRole('button', { name: /왜 이 가격/ }).click()
const why = await p.getByText('계산에 쓴 마지막 거래는').first().innerText(); await shot('4-why')
console.log(JSON.stringify({ 결과: result, 답: why, 요청: n, 오류: [...new Set(bad)] }, null, 1))
await b.close()
process.exit(bad.length ? 1 : 0)
