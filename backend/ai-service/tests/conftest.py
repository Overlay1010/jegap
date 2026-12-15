"""ai 스키마 테스트 준비: 파이프라인 계정으로 스키마를 적용하고 테스트마다 ai 표를 비운다.
DB가 없으면 로컬은 건너뛰고, CI에서는 실패한다 (분석 API 테스트와 같은 규칙)."""

import os

# 테스트는 돈이 드는 외부 호출을 절대 하지 않는다: 키를 빈 값으로 먼저 넣어 .env가 덮지 못하게 (load_dotenv는 있는 값을 덮지 않음).
# 서비스가 다시 떠도(lifespan) 진짜 Claude · Langfuse 클라이언트를 만들 수 없다 — 2026-12-14 실제 호출이 새어 나간 뒤 추가
for _k in ("ANTHROPIC_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "KAKAO_REST_API_KEY", "ODSAY_API_KEY"):
    os.environ[_k] = ""
os.environ.setdefault("JEGAP_AI_IP_SALT", "test-salt")
os.environ["JEGAP_ANALYSIS_URL"] = "http://127.0.0.1:9"  # 녹화 응답을 안 끼운 테스트가 진짜 분석 API에 닿지 않게

import psycopg  # noqa: E402
import pytest  # noqa: E402
from jegap_pipeline import db, serving  # noqa: E402

OWNER = db.conninfo()
try:
    psycopg.connect(OWNER, connect_timeout=2).close()
    HAVE_DB = True
except psycopg.OperationalError:
    if os.environ.get("CI"):
        raise
    HAVE_DB = False

if HAVE_DB:
    with psycopg.connect(OWNER, autocommit=True) as _c:
        serving.apply_schema(_c)


@pytest.fixture
def clean_ai():
    if not HAVE_DB:
        pytest.skip("DB 없음")
    with psycopg.connect(OWNER, autocommit=True) as c:
        c.execute("TRUNCATE ai.feedback, ai.answer, ai.call, ai.usage_daily RESTART IDENTITY CASCADE")
    yield OWNER


@pytest.fixture
def store(clean_ai):
    from jegap_ai.store import Store

    s = Store()
    yield s
    s.close()
