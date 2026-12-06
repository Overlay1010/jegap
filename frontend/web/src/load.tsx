// 불러오기 · 상태 표시 (모든 화면 공통, 설계 4-6: 로딩 · 오류 + 다시 시도)
import { useEffect, useState } from 'react'
import { T } from './copy.ts'

export function useLoad<T>(f: () => Promise<T>, deps: unknown[]): { data?: T; error?: boolean; reload: () => void } {
  const [state, setState] = useState<{ data?: T; error?: boolean }>({})
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    setState({})
    f().then((data) => live && setState({ data }), () => live && setState({ error: true }))
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n])
  return { ...state, reload: () => setN(n + 1) }
}

export function Status({ error, reload }: { error?: boolean; reload: () => void }) {
  return error
    ? <p role="alert" className="status">{T.error} <button className="link" onClick={reload}>{T.retry}</button></p>
    : <div className="skeleton" aria-busy="true" aria-label={T.loading}><i /><i /><i /></div>
}

// 앱 안 이동은 기록에 표시를 남긴다 → 닫기(×)가 그 표시가 있을 때만 뒤로, 아니면 첫 화면 (바로 들어온 링크에서 서비스 밖으로 나가지 않게)
const move = (h: string, replace: boolean) => {
  const state = { jegap: replace ? (window.history.state?.jegap ?? false) : true }
  if (replace) window.history.replaceState(state, '', h)
  else window.history.pushState(state, '', h)
  window.dispatchEvent(new HashChangeEvent('hashchange'))
}
export const go = (h: string) => move(h, false)
export const swap = (h: string) => move(h, true)   // 평형 바꾸기처럼 같은 화면 안 변경 — 기록을 늘리지 않음
export const cameInApp = () => window.history.state?.jegap === true
// <a href>를 누르면 앱 안 이동으로 (주소 · 새 탭 열기는 그대로)
export const linkTo = (h: string) => (e: React.MouseEvent) => {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
  e.preventDefault()
  go(h)
}
