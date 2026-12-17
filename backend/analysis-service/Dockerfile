# 빌드: 저장소 루트에서 docker build -f backend/analysis-service/Dockerfile -t jegap-analysis:<태그> .
# 코드가 <루트>/backend/analysis-service/ 깊이로 루트를 찾는다(.env · 설정 파일) → 이미지에서도 같은 깊이를 지킨다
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
RUN uv sync --frozen --no-dev --package jegap-analysis \
    --no-install-package lightgbm \
    --no-install-package pandas \
    --no-install-package pyarrow \
    --no-install-package scikit-learn \
    --no-install-package scipy \
    --no-install-package shapely \
    --no-install-package pyproj \
    --no-install-package openpyxl

FROM python:3.13.7-slim
WORKDIR /srv/backend/analysis-service
COPY --from=build /srv/.venv /srv/.venv
# 판정 규칙(apt_core.models.grade, numpy만 씀) 때문에 apt-core 소스가 필요하다. 모델 라이브러리는 위에서 뺐다
COPY --from=build /srv/packages/apt-core/src /srv/packages/apt-core/src
COPY --from=build /srv/backend/analysis-service/app app
COPY backend/pipeline/jegap_pipeline/schema.sql /srv/backend/pipeline/jegap_pipeline/schema.sql
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8000
# 접속 기록을 남기지 않는다(IP와 단지 번호가 함께 남는다). 앞단(Traefik)이 준 IP는 k3s 파드 대역에서 온 것만 믿는다
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "10.42.0.0/16"]
