// 지금 보는 지역과 공개된 지역 (2026-12-29). 검색 · 제목이 시도 이름을 붙일지, 어디까지 찾을지 정한다
import { createContext } from 'react'
import type { Area } from './route.ts'

export const Scope = createContext<{ area: Area; areas: Area[] }>({ area: 'seoul', areas: ['seoul'] })
