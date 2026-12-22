# 빌드: 저장소 루트에서 docker build -f backend/ai-service/Dockerfile -t jegap-ai:<태그> .
# 코드가 <루트>/backend/ai-service/ 깊이로 루트를 찾는다(.env · 설정 파일) → 이미지에서도 같은 깊이를 지킨다
FROM ghcr.io/astral-sh/uv:0.13.5 AS uv

FROM python:3.13.7-slim AS build
COPY --from=uv /uv /bin/uv
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3
COPY pyproject.toml uv.lock ./
COPY backend/pipeline/pyproject.toml backend/pipeline/
COPY packages/apt-core packages/apt-core
COPY backend/analysis-service backend/analysis-service
COPY backend/ai-service backend/ai-service
RUN uv sync --frozen --no-dev --package jegap-ai

FROM python:3.13.7-slim
WORKDIR /srv/backend/ai-service
COPY --from=build /srv/.venv /srv/.venv
COPY --from=build /srv/backend/ai-service/jegap_ai jegap_ai
COPY --from=build /srv/backend/ai-service/prompts prompts
COPY --from=build /srv/backend/ai-service/ai_config.toml ./
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8001
# 접속 기록을 남기지 않는다(IP와 단지 번호가 함께 남는다). 앞단(Traefik)이 준 IP는 k3s 파드 대역에서 온 것만 믿는다
CMD ["uvicorn", "jegap_ai.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "10.42.0.0/16"]
