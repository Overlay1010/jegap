"""보여 주기 전 검사 (ai-design 6장 · v4-design 7-5): 답 속 숫자 대조 · 금지 표현. 평가 실행기도 같은 함수를 쓴다.

숫자 규칙 (테스트가 기준):
- 근거 JSON의 숫자를 **단위 묶음**별 허용 값으로 모은다 — 칸 이름으로(`*_pct` → %, `*price` · low · high · value_per_3_3m2 → 금액,
  `*_m` → 거리, `floor` · `last_floor` → 층 …), 문자열 속 숫자는 그 표기의 단위로, YYYY-MM-DD는 연 · 월 · 일로, 목록 길이는 개수로
- 답의 숫자 표기를 (값, 단위 배수, 소수 자리수, 단위 묶음)으로 뽑아 **같은 묶음의 값하고만** 대조한다. 단위 없는 숫자는 모든 묶음과 대조
- 금액은 억 · 만을 만원으로 합치고(28억 4,939만 = 284939), km는 m로. 소수 표기는 허용 값을 그 자리수로 반올림해 같으면 통과, 정수는 정확히
- %는 방향도 본다: 앞에 '-'가 있거나 뒤에 내려 · 하락 · 낮 · 빠지 · 줄면 음수, 올라 · 상승 · 높 · 더하면 양수 — 근거 값의 부호와 같아야 통과,
  방향 말이 없으면 크기만 본다
- 빈칸 기호 ○나 근거의 영어 칸 이름(area_m2)이 남아 있으면 근거에 없는 숫자로 본다
(리뷰 지적 2026-12-14: 처음에는 값만 봐서 29층 · 31일 · 세대수 값으로 틀린 % · 연 · 거리가 통과했다)
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from functools import cache

from .config import PROMPTS

NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
MONEY = re.compile(rf"({NUM})\s*억(?:\s*({NUM})\s*만)?|({NUM})\s*만")
BUCKET = re.compile(r"(?:\s?원)?대(?![비출단])")  # "28억대" = 28억 이상 29억 미만
UNIT_LABEL = re.compile(r"3\.3\s*㎡(?:\s*\(평\))?\s*당")  # 화면 단위 표기 (glossary)
TOKEN = re.compile(rf"(-\s*)?({NUM})\s*(km|%|m(?![a-zA-Z²])|m²|개월|세대|시간|년|월|일|층|건|곳|분|㎡|평|개|번|회|주)?")
DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
WEEKS_KEY = re.compile(r"_(\d+)w(?:_|$)")
BLANK = re.compile("○+")  # 지시문의 "○○구 · ○%"를 채우지 않고 옮겨 쓴 것
SITE = re.compile(r"\s*\((?:https?://)?[\w.-]+\.kr/?\)")  # 글 속 괄호 주소 — 링크는 화면이 답 아래에 따로 보여 준다
FIELD = re.compile(r"[a-z]+_[a-z0-9_]+")  # 근거의 칸 이름을 그대로 쓴 것 (단지 · 학교 이름에는 밑줄이 없다)
SHORT = re.compile(rf"({NUM})(?=\s*[→~]\s*(?:{NUM})\s*(%|년))")  # "90→80%"의 90도 %다
YEARS = re.compile(r"(?<![\d,.])(20\d{2})\s*~\s*(20\d{2})(?![\d,])")  # "2027~2028"
DOWN = re.compile(r"^\S{0,4}\s*(?:를|을)?\s*(?:내려|내렸|하락|낮|빠지|빠졌|줄|떨어|감소)")
FROM_PCT = re.compile(rf"({NUM})\s*%에서\s*$")  # "80%에서 70%로 낮아짐"의 70%는 변화량이 아니라 바뀐 뒤의 값
UP = re.compile(r"^\S{0,4}\s*(?:를|을)?\s*(?:올라|올랐|상승|높|더해|더하|더한|늘|증가)")

# 표기 단위 → 묶음. None = 단위 없음 (모든 묶음과 대조)
UNIT_KIND = {
    "%": "pct",
    "km": "dist",
    "m": "dist",
    "㎡": "area",
    "m²": "area",
    "평": "area",
    "층": "floor",
    "년": "year",
    "월": "date",
    "일": "date",
    "세대": "households",
    "시간": "time",
    "분": "time",
}
COUNT = ("건", "곳", "개", "번", "회", "주", "개월")


def _key_kind(key: str | None) -> str | None:
    """근거 칸 이름 → 묶음. 모르는 칸은 None (단위 없는 숫자하고만 대조)."""
    if not key:
        return None
    if key.endswith("_pct"):
        return "pct"
    if key.endswith("price") or key in ("low", "high", "value_per_3_3m2", "total"):
        return "money"
    if key.endswith("_m"):
        return "dist"
    if key in ("area_m2", "areas"):
        return "area"
    if key in ("floor", "last_floor", "floors"):
        return "floor"
    if key in ("built_year",):
        return "year"
    if key == "households":
        return "households"
    if key.endswith("_count"):
        return "count"
    return None


def _num(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _places(s: str) -> int:
    return len(s.split(".")[1]) if "." in s else 0


Allowed = dict  # 묶음 → 허용 값 목록 (pct는 부호 그대로)


def allowed_numbers(evidence) -> Allowed:
    out: dict[str | None, set[Decimal]] = {}

    def add(kind, v: Decimal):
        out.setdefault(kind, set()).add(v)

    def walk(x, key=None):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            kind = _key_kind(key)
            v = Decimal(str(x))
            add(kind, v if kind == "pct" else abs(v))
        elif isinstance(x, str):
            for y, m, d in DATE.findall(x):
                add("year", Decimal(y))
                add("date", Decimal(m))
                add("date", Decimal(d))
            for v, unit in SHORT.findall(x):
                add(UNIT_KIND[unit], _num(v))
            for v in (y for pair in YEARS.findall(x) for y in pair):
                add("year", Decimal(v))
            for value, mult, _p, _raw, kind, sign in _tokens(x):
                add(kind, value * mult * (sign or 1) if kind == "pct" else value * mult)
        elif isinstance(x, dict):
            for k, v in x.items():
                if w := WEEKS_KEY.search(k):  # gu_sale_4w_pct → "최근 4주"의 4
                    add("count", Decimal(w.group(1)))
                walk(v, k)
        elif isinstance(x, (list, tuple)):
            add("count", Decimal(len(x)))
            for v in x:
                walk(v, key)

    walk(evidence)
    return {k: sorted(float(v) for v in vs) for k, vs in out.items()}


def _sign(text: str, start: int, end: int, minus: bool) -> int | None:
    if minus:
        return -1
    after = text[end : end + 12]
    sign = -1 if DOWN.match(after) else 1 if UP.match(after) else None
    before = FROM_PCT.search(text[:start])
    if sign and before and after.startswith("로"):
        fell = _num(re.search(NUM, text[start:end]).group()) < _num(before.group(1))
        return None if fell == (sign < 0) else -1  # 방향이 거꾸로면 근거의 양수와 안 맞게
    return sign


def _tokens(text: str) -> list[tuple[Decimal, Decimal, int, str, str | None, int | None]]:
    """(쓴 값, 단위 배수, 소수 자리수, 원문, 묶음, 부호). 기본 단위 값 = 쓴 값 × 배수 (만원 · m · 그 밖은 그대로)."""
    text = UNIT_LABEL.sub(" ", text)
    found = []
    for m in DATE.finditer(text):  # 2026-11-23은 날짜 하나로 (쪼개 읽으면 "-23 주"가 된다)
        y, mo, d = m.groups()
        found.append((Decimal(y + mo + d), Decimal(1), 0, m.group(0), "fulldate", None))
    text = DATE.sub(" ", text)
    for m in MONEY.finditer(text):
        if m.group(3):  # n만
            found.append((_num(m.group(3)), Decimal(1), _places(m.group(3)), m.group(0), "money", None))
        elif m.group(2):  # a억 b만 — 정수로만 쓴다
            found.append((_num(m.group(1)) * 10000 + _num(m.group(2)), Decimal(1), 0, m.group(0), "money", None))
        else:  # a억 · 28.5억
            kind = "bucket" if BUCKET.match(text, m.end()) and "." not in m.group(1) else "money"
            found.append((_num(m.group(1)), Decimal(10000), _places(m.group(1)), m.group(0), kind, None))
    rest = MONEY.sub(" ", text)
    for m in TOKEN.finditer(rest):
        unit = m.group(3)
        kind = "count" if unit in COUNT else UNIT_KIND.get(unit)
        mult = Decimal(1000) if unit == "km" else Decimal(1)
        sign = _sign(rest, m.start(), m.end(), bool(m.group(1))) if kind == "pct" else None
        found.append((_num(m.group(2)), mult, _places(m.group(2)), m.group(0).strip(), kind, sign))
    return found


def _match(value: Decimal, mult: Decimal, places: int, allowed: list[Decimal]) -> bool:
    if places == 0:
        return any(a == value * mult for a in allowed)
    q = Decimal(1).scaleb(-places)
    return any((a / mult).quantize(q, ROUND_HALF_UP) == value.quantize(q, ROUND_HALF_UP) for a in allowed)


def unmatched_numbers(text: str, allowed: Allowed) -> list[str]:
    """근거에 없는 숫자 표기와 안 채운 빈칸(○) · 영어 칸 이름 목록 (빈 목록 = 통과)."""
    names = FIELD.findall(text)
    text = FIELD.sub(" ", text)  # area_m2의 2를 숫자로 읽지 않게
    al = {k: [Decimal(str(a)) for a in vs] for k, vs in allowed.items()}
    every = [a.copy_abs() for vs in al.values() for a in vs]
    bad = []
    for value, mult, places, raw, kind, sign in _tokens(text):
        if kind is None:
            pool = every
        elif kind == "pct":
            vals = al.get("pct", [])
            pool = [a.copy_abs() for a in vals if sign is None or (a < 0) == (sign < 0) or a == 0]
        elif kind == "bucket":
            pool = [a // mult * mult for a in al.get("money", [])]
        else:
            pool = al.get(kind, [])
        if not _match(value, mult, places, pool):
            bad.append(raw)
    return bad + BLANK.findall(text) + names


@cache
def _banned() -> tuple[str, ...]:
    return tuple((PROMPTS / "banned.txt").read_text(encoding="utf-8").split())


def banned_words(text: str) -> list[str]:
    """목록의 말이 그대로 들어 있는 것만 (목록 순서). '비싸지'는 '비싸다'가 아니다."""
    return [w for w in _banned() if w in text]
