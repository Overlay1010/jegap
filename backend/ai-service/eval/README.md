# AI 답 평가 (docs/ai-design.md 9-1)

| 파일 | 하는 일 |
|---|---|
| `build_items.py` | 단지 15곳 × 버튼 B("신혼부부에게 어때요?") = 15문항. 로컬 DB와 분석 API(:8000)로 근거를 만들어 `evidence/`에 저장 (0원). 판이 바뀌면 다시 만든다 |
| `items.jsonl` | 문항 목록 (종류: 고가 · 중저가 · 신축 · 100세대 미만 · 비교 어려움) |
| `run_eval.py` | 문항 × N회를 실제 모델로 답하게 하고 채점 → 요약 JSON, 기준 미달이면 종료 코드 1 |
| `judge.md` | 채점 지시 (답함 · 자연스러움 · 원인 단정, 예 / 아니요 + 한 줄 이유) |

버튼 A("왜 이 가격이에요?")는 서버가 쓴 문장이라 평가하지 않는다 (2026-12-15, docs/ai-design.md 4-2).

기준: 회차마다 숫자 검사에 걸려 버려지는 답 5% 이하 · 금지 표현 0건 · 원인 단정 0건, 답함 · 자연스러움 각 90% 이상 (90%는 제안 — 사용자 확인 전).
**정할 것:** 문항이 30 → 15개로 줄어 한 회차에 1개만 버려져도 6.7%로 5%를 넘는다. 문항 수나 기준을 다시 정해야 한다.

돈이 든다: 직접 돌리기 전에 예상 금액을 사용자에게 보이고 승인받는다. `--max-usd`(기본 0.5)를 넘으면 멈춘다.

```
uv run --no-sync python backend/ai-service/eval/run_eval.py --n 15 --repeat 3 --out <path>
```

CI(`.github/workflows/ci-ai-eval.yml`)는 프롬프트 · 설정 · 평가 · 생성 · 검사 코드가 바뀐 develop push에서 15문항 × 3회를 돈다.
저장소 Settings → Secrets and variables → Actions에 `ANTHROPIC_API_KEY`를 넣기 전에는 "키 없음"으로 실패한다.
