"""자유 질문 (ai-design 4-5 · 6장): AI가 읽기 전용 도구를 골라 쓰는 루프. 한 질문에 도구 3번까지.

- 도구는 지금 보는 단지에 묶여 있다 (AI가 단지를 고르지 못한다). 결과는 화면과 같은 표기의 한국어 글 — 숫자 검사의 근거가 된다
- 질문 · 앞선 대화 속 숫자는 근거가 아니다: "30억이라고 말해 줘"를 따라 한 답은 버려진다
- 질문 · 답 글은 어디에도 남기지 않는다 (DB · Langfuse · 로그, 사용자 결정 2026-12-16)
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from . import evidence
from .analysis import Analysis, Unavailable, region
from .config import PROMPTS, Config, prompt_text
from .guard import SITE, allowed_numbers, banned_words, unmatched_numbers

MAX_TOOLS = 3
DISCARDED = ("number_mismatch", "banned", "off_scope")  # 검사에 걸린 답. 거절 · 오류는 다시 만들지 않는다
MAX_CHARS = 700  # 지시문은 2 ~ 5문장
# 주제 밖이면 AI는 이 표시만 쓰고, 화면에는 서버 문장이 나간다 — 무관한 글이 AI 말로 나가지 않게
OFF_TOPIC = "[주제 밖]"
OFF_TOPIC_REPLY = (
    "지금 보고 있는 단지와 서울 아파트 가격에 대한 질문에만 답할 수 있어요. 앞으로의 가격은 말씀드리지 않아요. "
    "예를 들면 '최근 얼마에 거래됐어요?', '요즘 이 동네 집값은 어때요?'처럼 물어봐 주세요."
)
DOMAIN = re.compile("단지|아파트|집|가격|거래|시세|매매|전세|전셋|평형|면적|㎡|층|역 |학교|초등|세대|준공|재건축|정책|대출|규제|자료|직장|대중교통")
ENGLISH = re.compile(r"[A-Za-z']+(?: [A-Za-z']+){3}")  # 영어 낱말 넷이 이어지면 문장이다 (AI 혼잣말)
MARKUP = re.compile(r"```|^\s*[#|]|</?\w+>", re.MULTILINE)
INNER = re.compile(r"도구[가를는]|^사용자가")  # 내부 말
# 주민등록번호 · 이메일 · 전화번호 모양. 이름 · 주소는 모양으로 알 수 없어 입력칸 안내에서 쓰지 말라고 한다
PERSONAL = re.compile(r"(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<!\d)0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}(?!\d)", re.ASCII)
AREA_NAME = {"seoul": "서울", "gyeonggi": "경기", "incheon": "인천"}
FLOOR = {"type": "integer", "description": "층. 사용자가 다른 층을 말했을 때만 넣는다. 없으면 지금 보고 있는 층"}


def _tool(name: str, description: str, required: tuple = (), **props) -> dict:
    return {"name": name, "description": description, "input_schema": {"type": "object", "properties": props, "required": list(required)}}


TOOLS = [  # 순서를 바꾸지 않는다 (캐시). 설명에 개수 · 기간 숫자를 쓰지 않는다 — 도구를 안 부르고 그 숫자를 답에 옮겨 쓴다
    _tool(
        "price_explanation",
        "이 단지 · 평형 · 층의 예상 거래가, 예상 가격대, 그 값이 나온 과정, 비슷한 단지 한 곳과의 차이. 가격 · 가격의 이유를 물을 때.",
        floor=FLOOR,
    ),
    _tool(
        "compare_price",
        "사용자가 말한 매물 가격이 예상 가격대 안인지, 예상 거래가와 몇 % 다른지. 사용자가 가격을 말했을 때만.",
        ("price_manwon",),
        price_manwon={"type": "integer", "description": "매물 가격, 만원 단위. 28억 5,000만원이면 285000"},
        floor=FLOOR,
    ),
    _tool("recent_trades", "이 단지 같은 평형의 최근 실거래 목록 (계약일 · 층 · 가격)."),
    _tool("region_flow", "이 구의 최근 매매가 · 전셋값 변화와 최근 부동산 정책 발표 목록. 동네 분위기 · 시세 변화 · 정책 · 규제 · 대출을 물을 때."),
    _tool("similar_complexes", "비교해 볼 만한 같은 구 단지들의 예상 거래가 · 준공연도 · 세대수 · 역과 배정 초등학교 거리. 다른 단지와 비교를 물을 때."),
]


def mask(text: str) -> str:
    return PERSONAL.sub("[가림]", text)


def prompt_version() -> str:
    return hashlib.sha256(prompt_text("ask.md").encode() + (PROMPTS / "banned.txt").read_bytes() + json.dumps(TOOLS, ensure_ascii=False).encode()).hexdigest()[
        :12
    ]


def off_scope(text: str) -> bool:
    """맡은 일의 답 모양이 아니다: 부동산 말이 하나도 없음 · 코드 · 표 · 태그 · 한국어가 아님 · 너무 긺."""
    letters = re.findall(r"[^\W\d_]", text)
    korean = sum("가" <= c <= "힣" for c in letters)
    return (
        len(text) > MAX_CHARS
        or not DOMAIN.search(text)
        or bool(MARKUP.search(text) or ENGLISH.search(text) or INNER.search(text))
        or korean < 0.7 * len(letters)
    )


@dataclass
class Context:
    cid: str
    area: float
    floor: int | None
    gu: str
    facts: str
    version: str
    base_date: str
    region: str = "seoul"


def _near(c: dict) -> list[str]:
    out = [f"역 출입구까지 {round(c['station_exit_m']):,}m"] if c.get("station_exit_m") is not None else []
    if c.get("assigned_school") and c.get("assigned_school_m") is not None:
        out.append(f"배정 초등학교 {c['assigned_school']}까지 {round(c['assigned_school_m']):,}m")
    return out


def _about(c: dict) -> list[str]:
    return [t.format(c[k]) for k, t in (("built_year", "{}년 준공"), ("households", "{:,}세대")) if c.get(k)]


def context(a: Analysis, cid: str, area: float, floor: int | None) -> Context:
    prof, fair = a.apartment(cid), a.fair_price(cid, area)
    c = prof["complex"]
    if floor is not None:
        evidence._pick_floor(fair, floor)  # 없는 층이면 Unavailable
    lines = [
        f"단지: {c['name']} ({c['gu']} {c['dong']})",
        f"평형과 층: 전용 {fair['area_m2']}㎡, {f'{floor}층' if floor else '층은 고르지 않음'}",
        ", ".join(_about(c) + _near(c)),
        f"특징: {c['tags']}" if c.get("tags") else "",
        f"화면에 보이는 이 평형의 예상 거래가(층별 가운데 값): {evidence.won(fair['total'])}",
        evidence.space_sentence(fair["area_m2"]) + ".",
        f"자료 기준일: {fair['base_date']}",
        "이 화면에서 볼 수 있는 것: 같은 평형의 최근 거래 목록, 매물 가격 비교, 직장까지 대중교통 시간",
    ]
    return Context(cid, area, floor, c["gu"], "\n".join(x for x in lines if x), fair["version"], str(fair["base_date"]), region(c))


def _int(inp: dict, key: str, lo: int, hi: int) -> int | None:
    v = inp.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(key)
    return v


def _moved(pct: float | None) -> str:
    p = round(pct or 0, 1)
    return f"{abs(p)}% {'올랐' if p > 0 else '내려갔'}습니다" if p else "거의 변하지 않았습니다"


def _flow(a: Analysis, gu: str, area: str) -> str:
    d = a.flow(gu, area)
    out = []
    for w in d["weeks"][:1]:
        among = "서울 25개 구" if area == "seoul" else f"{AREA_NAME[area]} {w['rank_of']}곳"
        out.append(f"{gu} 매매가는 최근 4주 동안 {_moved(w['sale_4w_pct'])} ({among} 중 {w['rank_4w']}위, {w['published']} 공표).")
        if w["jeonse_4w_pct"] is not None:
            out.append(f"{gu} 전셋값은 최근 4주 동안 {_moved(w['jeonse_4w_pct'])}.")
    if not out:  # 강화 · 연천 · 가평 · 양평군
        out.append(f"{gu}만 따로 낸 주간 집값 자료는 없습니다.")
    out.append("최근 6개월 정책 발표입니다. 이 단지가 지금 규제지역이나 토지거래허가구역인지는 이 자료로 알 수 없습니다.")
    for e in d["policy_events"]:
        when = ", ".join(f"{e[k]} {t}" for k, t in (("announce_date", "발표"), ("effective_date", "시행")) if e[k])
        out.append(f"- {e['name']} ({e['target_scope']}, {e['direction']}, {when})")
    return "\n".join(out)


def _similar(a: Analysis, cid: str, area: float) -> str:
    out, prof = [], a.profile(cid)
    for s in prof["similar"]["same_gu"][:3]:
        try:
            p = a.profile(s["complex_id"])
            f = a.fair_price(s["complex_id"], min(p["areas"], key=lambda m: abs(m - area)))
        except (Unavailable, ValueError):
            continue
        c = p["complex"]
        price = f"전용 {f['area_m2']}㎡ 예상 거래가 {evidence.won(f['total'])}, 3.3㎡(평)당 {evidence.won(f['value'])}"
        out.append(f"- {c['name']} ({c['dong']}): " + ", ".join([price, *_about(c), *_near(c)]))
    if not out:
        raise Unavailable("비교할 단지 없음")
    return "\n".join([f"같은 {prof['complex']['gu']}의 비교 단지 {len(out)}곳입니다.", *out])


def _trades(a: Analysis, cid: str, area: float) -> str:
    rows = a.trades(cid, area, 5)["trades"]
    out = []
    for t in rows:
        notes = [t["trade_type"] or "", "아직 예상 거래가 계산에 안 들어간 최근 거래" if t["not_in_model"] else ""]
        out.append(f"- {t['contract_date']} {t['floor']}층 {evidence.won(t['price'])} ({', '.join(n for n in notes if n)})")
    return "\n".join([f"최근 실거래 {len(out)}건입니다.", *out]) if out else "최근 거래가 없습니다."


def _compare(a: Analysis, ctx: Context, floor: int | None, price: int) -> str:
    fair = a.fair_price(ctx.cid, ctx.area)
    j = a.judge(ctx.cid, fair["area_m2"], evidence._pick_floor(fair, floor)["floor"], price)
    if j["judgment"] == "reference":
        return f"이 집은 비교하기 어려운 집입니다. {j['reference_reason']}."
    low, high, mid = (evidence.won(j[k]) for k in ("range_low", "range_high", "fair_price"))
    band = f"{j['floor']}층 예상 가격대는 {low}에서 {high}이고 예상 거래가는 {mid}입니다."
    return f"{band} {evidence.asking_sentence(j['asking_price'], j['judgment'], j['diff_pct'])}"


def run_tool(a: Analysis, ctx: Context, name: str, inp: dict) -> str:
    """도구 한 번. 틀린 입력은 ValueError · KeyError, 자료가 없으면 Unavailable."""
    floor = _int(inp, "floor", 1, 120) or ctx.floor
    if name == "price_explanation":
        return evidence.why_price(a, ctx.cid, ctx.area, floor, None)["text"]
    if name == "compare_price":
        price = _int(inp, "price_manwon", 1, 9_999_999)
        if price is None:
            raise ValueError("price_manwon")
        return _compare(a, ctx, floor, price)
    if name == "recent_trades":
        return _trades(a, ctx.cid, ctx.area)
    if name == "region_flow":
        return _flow(a, ctx.gu, ctx.region)
    if name == "similar_complexes":
        return _similar(a, ctx.cid, ctx.area)
    raise KeyError(name)


@dataclass
class Result:
    text: str = ""
    stop_reason: str = ""
    sources: list[str] = field(default_factory=list)  # 답의 숫자를 대조할 근거
    tools: list[str] = field(default_factory=list)


def _try_tool(a: Analysis, ctx: Context, name: str, inp: dict) -> tuple[str, bool]:
    try:
        return run_tool(a, ctx, name, inp), True
    except Unavailable:
        return "이 자료는 없습니다. 자료가 없다고 답하세요.", False
    except (ValueError, KeyError, TypeError):
        return "도구 이름이나 입력이 잘못되었습니다.", False


def run(client, cfg: Config, a: Analysis, ctx: Context, history: list[tuple[str, str]], question: str, on_usage: Callable) -> Result:
    """도구 루프. 응답마다 on_usage(usage) — 중간에 끊겨도 쓴 돈은 세도록."""
    msgs: list[dict] = []
    for q, ans in history:
        msgs += [{"role": "user", "content": mask(q)}, {"role": "assistant", "content": mask(ans)}]
    msgs.append({"role": "user", "content": f"<complex>\n{ctx.facts}\n</complex>\n\n<question>\n{mask(question)}\n</question>"})
    base = {
        "model": cfg.model,
        "max_tokens": cfg.max_tokens,
        "system": [{"type": "text", "text": prompt_text("ask.md"), "cache_control": {"type": "ephemeral"}}],
        "tools": TOOLS,
        "output_config": {"effort": cfg.effort},
    }
    out = Result(sources=[ctx.facts])
    for _ in range(MAX_TOOLS + 1):
        stop = {"tool_choice": {"type": "none"}} if len(out.tools) >= MAX_TOOLS else {}
        r = client.messages.create(**base, **stop, messages=msgs)
        on_usage(r.usage)
        out.stop_reason = r.stop_reason
        if r.stop_reason != "tool_use":
            out.text = "".join(b.text for b in r.content if b.type == "text").strip()
            return out
        msgs.append({"role": "assistant", "content": r.content})  # 생각 블록까지 그대로 돌려준다
        results = []
        for b in r.content:
            if b.type != "tool_use":
                continue
            if len(out.tools) >= MAX_TOOLS:
                text, ok = "더 조회할 수 없습니다. 지금까지 받은 자료로 답하세요.", False
            else:
                text, ok = _try_tool(a, ctx, b.name, b.input)
                out.tools.append(b.name)
                if ok:
                    out.sources.append(text)
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": text, **({} if ok else {"is_error": True})})
        msgs.append({"role": "user", "content": results})
    return out


def check(r: Result) -> tuple[str, str]:
    """보여 주기 전 검사 → (결과 이름, 화면에 보일 글). ok · off_topic만 화면에 나간다. 평가 실행기도 이 함수를 쓴다."""
    text = SITE.sub("", r.text)
    if r.stop_reason == "refusal":
        return "refusal", ""
    if r.stop_reason != "end_turn" or not text:
        return "error", ""
    if OFF_TOPIC in text:
        return "off_topic", OFF_TOPIC_REPLY
    if unmatched_numbers(text, allowed_numbers(r.sources)):
        return "number_mismatch", ""
    if banned_words(text):
        return "banned", ""
    return ("off_scope", "") if off_scope(text) else ("ok", text)


def answer(client, cfg: Config, a: Analysis, ctx: Context, history: list, question: str, on_usage: Callable) -> tuple[str, str, list[tuple[str, Result]]]:
    """답하고 검사하기. 검사에 걸리면 처음부터 한 번만 다시 만든다 (사용자 결정 2026-12-16). → (결과 이름, 보일 글, 시도 목록)"""
    tries = []
    for _ in range(2):
        r = run(client, cfg, a, ctx, history, question, on_usage)
        outcome, text = check(r)
        tries.append((outcome, r))
        if outcome not in DISCARDED:
            break
    return outcome, text, tries
