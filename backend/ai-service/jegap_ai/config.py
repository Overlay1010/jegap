"""설정 파일 · 비용 계산 · 프롬프트 버전 (v4-design 7-4)."""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "ai_config.toml"
PROMPTS = ROOT / "prompts"


@dataclass(frozen=True)
class Price:
    input: float
    cache_write: float
    cache_read: float
    output: float
    long_over: int | None = None
    long_multiplier: float = 1.0


@dataclass(frozen=True)
class Config:
    model: str
    effort: str
    max_tokens: int
    timeout_s: int
    max_retries: int
    prices: dict[str, Price]
    daily_usd: float
    monthly_usd: float
    ip_daily: int
    odsay_daily: int
    ask_session: int
    ask_ip_daily: int
    newlywed_by_ai: bool
    areas: tuple[str, ...]


def load(path: Path = CONFIG) -> Config:
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    lim = d["limits"]
    return Config(
        model=d["model"],
        effort=d["effort"],
        max_tokens=d["max_tokens"],
        timeout_s=d["timeout_s"],
        max_retries=d["max_retries"],
        prices={k: Price(**v) for k, v in d["prices"].items()},
        daily_usd=lim["daily_usd"],
        monthly_usd=lim["monthly_usd"],
        ip_daily=lim["ip_daily"],
        odsay_daily=lim["odsay_daily"],
        ask_session=lim["ask_session"],
        ask_ip_daily=lim["ask_ip_daily"],
        newlywed_by_ai=d["newlywed_by_ai"],
        areas=tuple(d["areas"]),
    )


def cost_usd(usage, price: Price) -> float:
    """응답 usage × 가격표. 프롬프트(입력 + 캐시 쓰기 + 캐시 읽기)가 long_over를 넘으면 모든 단가 × long_multiplier (Haiku 5.5, v4-design 4-2)."""
    inp, out = usage.input_tokens or 0, usage.output_tokens or 0
    write, read = usage.cache_creation_input_tokens or 0, usage.cache_read_input_tokens or 0
    m = price.long_multiplier if price.long_over is not None and inp + write + read > price.long_over else 1.0
    return m * (inp * price.input + write * price.cache_write + read * price.cache_read + out * price.output) / 1e6


def prompt_version(question: str, prompts: Path = PROMPTS) -> str:
    """system.md + {question}.md + banned.txt 바이트의 sha256 앞 12자 — 하나라도 바뀌면 새 버전 (답 저장 키 · 추적에 쓴다)."""
    h = hashlib.sha256()
    for p in (prompts / "system.md", prompts / f"{question}.md", prompts / "banned.txt"):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def prompt_text(name: str, prompts: Path = PROMPTS) -> str:
    return (prompts / name).read_text(encoding="utf-8")
