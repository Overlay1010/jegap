"""평가 문항 만들기 (0원): 로컬 DB에서 단지 15곳을 고르고 로컬 분석 API(:8000)로 근거 묶음을 만들어 evidence/에 저장한다.
평가 때는 이 파일만 읽어 분석 API · DB 없이 돈다. 판이 바뀌면 다시 만든다 (근거 숫자가 판마다 다르다).

단지 15곳 = 비교 가능 고가 3 · 중저가 3 · 신축(2020년+) 3 · 100세대 미만 3 · 비교하기 어려운 집 3 (ai-design 9-1).
비교 가능한 집 중 절반은 호가(예상 거래가 + 6%)를 넣어 호가 비교 문장도 본다. 순서는 종류를 섞어 앞 20문항(CI)에도 다 들어가게.
  uv run --no-sync python backend/ai-service/eval/build_items.py
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import psycopg
from jegap_ai.analysis import Analysis
from jegap_ai.evidence import newlywed, why_price
from jegap_pipeline import db

HERE = Path(__file__).resolve().parent
BASE = """SELECT a.complex_id, a.pyeong, c.households, c.built_year, a.total, a.judgeable
          FROM serving.area_version a JOIN serving.serving_current s USING (version, base_date) JOIN serving.complex c USING (complex_id)
          WHERE a.is_default AND {where} ORDER BY {order} LIMIT 3"""
KINDS = {
    "고가": ("a.judgeable AND a.n1 >= 5", "a.total DESC"),
    "중저가": ("a.judgeable AND a.n1 >= 5 AND a.total < 80000", "md5(a.complex_id)"),
    "신축": ("a.judgeable AND c.built_year >= 2020", "md5(a.complex_id)"),
    "100세대 미만": ("a.judgeable AND c.households < 100", "md5(a.complex_id)"),
    "비교 어려움": ("NOT a.judgeable", "md5(a.complex_id)"),
}


def pick() -> list[dict]:
    with psycopg.connect(db.conninfo()) as c:
        by = {
            k: [
                dict(zip(("cid", "area", "households", "built", "total", "judgeable"), r, strict=True), kind=k)
                for r in c.execute(BASE.format(where=w, order=o)).fetchall()
            ]
            for k, (w, o) in KINDS.items()
        }
    return [by[k][i] for i in range(3) for k in KINDS]  # 종류를 돌아가며


def main() -> None:
    a = Analysis()
    (HERE / "evidence").mkdir(exist_ok=True)
    lines = []
    for n, cx in enumerate(pick(), 1):
        asking = round(cx["total"] * 1.06) if cx["judgeable"] and n % 2 == 0 else None
        for q, ev in (("why_price", why_price(a, cx["cid"], cx["area"], None, asking)), ("newlywed", newlywed(a, cx["cid"], cx["area"], None))):
            f = f"evidence/{n:02d}-{q}.json"
            (HERE / f).write_text(json.dumps(asdict(ev), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            row = {"id": f"{n:02d}-{q}", "question": q, "kind": cx["kind"], "complex_id": cx["cid"], "area": cx["area"], "asking": asking}
            lines.append(row | {"evidence": f})
    (HERE / "items.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    print(len(lines), "문항")


if __name__ == "__main__":
    main()
