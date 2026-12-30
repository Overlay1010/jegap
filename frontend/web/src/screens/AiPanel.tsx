// AI 상담 (docs/ai-design.md 4장): 버튼 A · B는 서버 문장(B는 2026-12-16부터), C(통근)는 카드. AI가 쓴 글은 자유 질문뿐.
// 단지 패널 위에 겹치는 오른쪽 패널(좁은 화면은 같은 클래스로 아래 시트). 숫자는 ai-service가 검사한 글 그대로 보여 준다.
import { useEffect, useRef, useState } from 'react'
import { api, type AiAnswer, type AiChip, type AiFallback, type AiQuestion, type AskReply, type Commute, type CommuteFallback } from '../api.ts'
import { T } from '../copy.ts'
import { area as areaText } from '../format.ts'
import type { Area } from '../route.ts'

const ASK_AREAS: Area[] = ['seoul']   // AI가 글을 쓰는 자유 질문은 평가를 통과한 지역만 (backend ai_config.toml의 areas와 같게)

type Props = { id: string; name: string; at: Area; area: number; floor?: number; asking?: number; onClose: (chip?: AiChip['target']) => void }
type Answer = { q: AiQuestion; r?: AiAnswer | AiFallback; failed?: boolean }
type Turn = { q: string; r?: AskReply; failed?: boolean }
type Card = { r?: Commute | CommuteFallback; failed?: boolean }
const WORK = 'jegap_workplace'   // 같은 탭 안에서 다시 묻지 않게 — 서버 · 기록에는 남기지 않는다 (설계 4-4 · 8장)

export default function AiPanel({ id, name, at, area, floor, asking, onClose }: Props) {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [askPlace, setAskPlace] = useState(false)
  const [place, setPlace] = useState(() => sessionStorage.getItem(WORK) ?? '')
  const [card, setCard] = useState<Card | null>(null)
  const [voted, setVoted] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([])   // 자유 질문 — 이 창에만 있고 닫으면 사라진다
  const [free, setFree] = useState(false)
  const [text, setText] = useState('')
  const last = useRef<HTMLDivElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  // 마지막으로 보낸 요청의 응답만 반영 — 질문을 빨리 바꾸면 늦게 온 앞 응답이 화면을 덮었다 (리뷰 I3)
  const askSeq = useRef(0)
  const cardSeq = useRef(0)
  useEffect(() => { title.current?.focus() }, [])

  useEffect(() => { last.current?.scrollIntoView({ block: 'nearest' }) }, [turns])
  const left = turns.reduce<number | undefined>((n, t) => t.r?.left ?? n, undefined)
  const waiting = turns.some((t) => !t.r && !t.failed)

  const send = () => {
    const q = text.trim()
    const history = turns.flatMap((t) => (t.r && 'text' in t.r ? [{ q: t.q, a: t.r.text }] : [])).slice(-2)
    const at = turns.length
    const done = (x: Partial<Turn>) => setTurns((ts) => ts.map((t, i) => (i === at ? { ...t, ...x } : t)))
    setText(''); setTurns([...turns, { q }])
    api.ai.ask({ complex_id: id, area, floor, question: q, history }).then((r) => done({ r }), () => done({ failed: true }))
  }
  const submitAsk = (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim() || waiting) return
    askSeq.current++; cardSeq.current++
    setAnswer(null); setAskPlace(false); setCard(null); setFree(true)
    send()
  }
  const commute = (p: string) => {
    const n = ++cardSeq.current
    setCard({})
    api.ai.commute({ complex_id: id, place: p }).then(
      (r) => n === cardSeq.current && setCard({ r }),
      () => n === cardSeq.current && setCard({ failed: true }),
    )
  }
  const ask = (q: AiQuestion) => {
    const n = ++askSeq.current
    setAnswer({ q }); setVoted(false); setAskPlace(false)
    if (q === 'why_price') { cardSeq.current++; setCard(null) }
    // 직장 정보는 B 요청에 넣지 않는다 — 넣었으면 B 답 아래에 통근 카드를 따로 (설계 4-3)
    else if (sessionStorage.getItem(WORK)) commute(sessionStorage.getItem(WORK)!)
    api.ai.answer({ complex_id: id, area, floor, asking_price: asking, question: q }).then(
      (r) => n === askSeq.current && setAnswer({ q, r }),
      () => n === askSeq.current && setAnswer({ q, failed: true }),
    )
  }
  const submitPlace = (e: React.FormEvent) => {
    e.preventDefault()
    const p = place.trim()
    if (!p) return
    sessionStorage.setItem(WORK, p)
    askSeq.current++
    setAnswer(null)
    commute(p)
  }
  const vote = (v: 1 | -1) => {
    if (voted || !answer?.r || 'fallback' in answer.r || !answer.r.answer_id) return
    setVoted(true)
    api.ai.feedback({ answer_id: answer.r.answer_id, vote: v }).catch(() => {})
  }

  const byAi = answer?.r && !('fallback' in answer.r) && answer.r.answer_id   // 서버 문장에는 없다 (api.ts)
  const pick = (k: AiQuestion | 'commute') => {
    setFree(false)
    if (k !== 'commute') return ask(k)
    askSeq.current++; setAnswer(null); setAskPlace(true)
  }
  const on = free ? 'free' : askPlace ? 'commute' : answer?.q
  const questions: { key: AiQuestion | 'commute'; label: string; hint: string }[] = [
    { key: 'why_price', label: T.qWhy, hint: T.qWhyHint },
    { key: 'newlywed', label: T.qNewlywed, hint: T.qNewlywedHint },
    { key: 'commute', label: T.qCommute, hint: T.qCommuteHint },
  ]
  return (
    <aside className="panel panel-right ai-panel" aria-label={T.aiOpen}>
      <div className="panel-head">
        <h1 ref={title} tabIndex={-1} className="ai-title">{T.aiTitle(name, areaText(area))}</h1>
        <button className="close" onClick={() => onClose()} aria-label={T.close}>×</button>
      </div>
      <div className="panel-body">
        {!on && (
          <div className="ai-start">
            <p>{T.aiAsk}</p>
            {questions.map((q) => <button key={q.key} onClick={() => pick(q.key)}><b>{q.label}</b><small>{q.hint}</small></button>)}
          </div>
        )}
        {free && turns.map((t, i) => (
          <div key={i} className="turn" ref={i === turns.length - 1 ? last : undefined}>
            <p className="ai-q">{t.q}</p>
            <div aria-live="polite"><TurnAnswer t={t} /></div>
          </div>
        ))}
        {askPlace && (
          <form className="form ai-place" onSubmit={submitPlace}>
            <label htmlFor="ai-place" className="label">{T.workplaceLabel}</label>
            <input id="ai-place" value={place} maxLength={60} placeholder={T.workplacePlaceholder} onChange={(e) => setPlace(e.target.value)} />
            <button type="submit" className="primary" disabled={!place.trim()}>{T.workplaceOk}</button>
          </form>
        )}
        <div aria-live="polite">
          {answer && <AnswerView a={answer} onChip={(t) => onClose(t)} />}
          {byAi && (
            <div className="votes">
              {voted ? <span className="muted small">{T.voteThanks}</span> : (
                <>
                  <button className="link" onClick={() => vote(1)} aria-label={T.voteUp}>👍</button>
                  <button className="link" onClick={() => vote(-1)} aria-label={T.voteDown}>👎</button>
                </>
              )}
            </div>
          )}
          {answer?.q === 'newlywed' && answer.r && !('fallback' in answer.r) && (
            <p className="small">{T.linksTitle}: {T.links.map(([n, u], i) => <span key={u}>{i > 0 && ' · '}<a href={u} target="_blank" rel="noreferrer">{n}</a></span>)}</p>
          )}
          {card && <CommuteView c={card} />}
        </div>
        <p className="muted small ai-notice">{byAi || free ? T.aiNotice : T.serverNotice}</p>
      </div>
      <div className="panel-foot ai-foot">
        {on && <div className="ai-next" role="group" aria-label={T.aiOpen}>
          {questions.map((q) => <button key={q.key} className={q.key === on ? 'chip on' : 'chip'} aria-pressed={q.key === on} onClick={() => pick(q.key)}>{q.label}</button>)}
        </div>}
        {!ASK_AREAS.includes(at) ? null : left === 0 ? <p className="note">{T.askDone}</p> : (
          <form className="ask" onSubmit={submitAsk}>
            <input value={text} maxLength={300} aria-label={T.askLabel} placeholder={T.askPlaceholder} enterKeyHint="send" autoComplete="off" onChange={(e) => setText(e.target.value)} />
            <button type="submit" disabled={!text.trim() || waiting}>{T.askSend}</button>
            <small className="muted ask-note">{left !== undefined && <b>{T.askLeft(left)} </b>}{T.askNote} <a href="#/privacy">{T.privacyLink}</a></small>
          </form>
        )}
      </div>
    </aside>
  )
}

function TurnAnswer({ t }: { t: Turn }) {
  if (t.failed) return <p role="alert" className="note">{T.aiFailed}</p>
  if (!t.r) return <div className="skeleton" aria-busy="true" aria-label={T.loading}><i /><i /><i /></div>
  if ('text' in t.r) return <p className="ai-answer">{t.r.text}</p>
  return <p role="alert" className="note">{{ limit: T.aiLimit, session_limit: T.askDone, check_failed: T.askFailed, error: T.aiFailed }[t.r.fallback]}</p>
}

function AnswerView({ a, onChip }: { a: Answer; onChip: (t: AiChip['target']) => void }) {
  if (a.failed) return <p role="alert">{T.aiFailed}</p>
  if (!a.r) return <div className="skeleton" aria-busy="true" aria-label={T.loading}><i /><i /><i /></div>
  if ('fallback' in a.r) return <p role="alert" className="note">{a.r.fallback === 'limit' ? T.aiLimit : T.aiFailed}</p>
  return (
    <>
      <p className="ai-answer">{a.r.text}</p>
      <div className="chips ai-chips" role="group" aria-label={T.aiChips}>
        {a.r.chips.map((c) => <button key={c.label} className="chip" onClick={() => onChip(c.target)}>{c.label} {c.value}</button>)}
      </div>
    </>
  )
}

function CommuteView({ c }: { c: Card }) {
  if (c.failed) return <p role="alert" className="commute">{T.commuteError}</p>
  if (!c.r) return <div className="skeleton" aria-busy="true" aria-label={T.loading}><i /><i /></div>
  if ('fallback' in c.r) {
    const m = { not_found: T.commuteNotFound, no_route: c.r.message ?? T.commuteError, limit: T.commuteLimit, error: T.commuteError }[c.r.fallback]
    return <p role="alert" className="note">{m}</p>
  }
  return (
    <div className="card commute">
      <p><strong>{c.r.place_name}</strong> <span className="muted small">{c.r.address}</span></p>
      <p>{T.commuteLine(c.r.minutes, c.r.transfers, c.r.walk_minutes)}</p>
      {c.r.steps?.length ? (
        <ol className="steps" aria-label={T.commuteSteps}>
          {c.r.steps.map((s, i) => (
            <li key={i} className={s.mode}>
              {s.mode === 'walk' ? T.stepWalk(s.minutes) : <><b>{T.stepRide(s.mode, s.line, s.minutes)}</b>{s.start && s.end && <small>{T.stepStops(s.mode, s.start, s.end, s.stops, s.exit)}</small>}</>}
            </li>
          ))}
        </ol>
      ) : c.r.lines.length > 0 && <p className="muted small">{c.r.lines.join(' → ')}</p>}
      <p className="muted small">{T.commuteNote}</p>
    </div>
  )
}
