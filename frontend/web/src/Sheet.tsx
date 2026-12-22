// 지도 위 창의 틀: 머리(손잡이 · 닫기)와 아래 막대는 고정, 가운데만 스크롤. 좁은 화면에서는 아래 시트 — 손잡이를 누르거나 끌어 크기를 바꾼다 (web-design 4장)
import { useRef, useState, type ReactNode } from 'react'
import { T } from './copy.ts'

type Props = { className: string; label: string; onClose?: () => void; head?: ReactNode; foot?: ReactNode; children: ReactNode }

export default function Sheet({ className, label, onClose, head, foot, children }: Props) {
  const [full, setFull] = useState(false)
  const from = useRef(0)
  const dragged = useRef(false)
  return (
    <aside className={`panel ${className}${full ? ' full' : ''}`} aria-label={label}>
      <div className="panel-head">
        <button className="grip" aria-label={full ? T.sheetShrink : T.sheetGrow}
          onPointerDown={(e) => { from.current = e.clientY; dragged.current = false; e.currentTarget.setPointerCapture(e.pointerId) }}
          onPointerUp={(e) => { const d = e.clientY - from.current; if (Math.abs(d) > 30) { dragged.current = true; setFull(d < 0) } }}
          onClick={() => { if (!dragged.current) setFull(!full); dragged.current = false }} />
        {head}
        {onClose && <button className="close" onClick={onClose} aria-label={T.close}>×</button>}
      </div>
      <div className="panel-body">{children}</div>
      {foot}
    </aside>
  )
}
