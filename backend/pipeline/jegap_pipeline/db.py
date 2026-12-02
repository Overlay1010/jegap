"""서빙 DB 접속 정보. JEGAP_DB(접속 문자열)가 있으면 그것, 없으면 로컬 compose DB + .env 비밀번호 (설계 5-3: 비밀값은 환경 변수로만)."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")   # 이미 있는 환경 변수는 덮지 않는다 (배포에서는 Secret이 넣는다)


def conninfo(user: str = "jegap", password_env: str = "JEGAP_DB_PASSWORD") -> str:
    if url := os.environ.get("JEGAP_DB"):
        return url
    if not (pw := os.environ.get(password_env)):
        raise RuntimeError(f"{password_env}가 없습니다 (.env 또는 환경 변수)")
    return f"host=127.0.0.1 port=5432 dbname=jegap user={user} password={pw}"
