# 빌드: 저장소 루트에서 docker build -f backend/pipeline/Dockerfile -t jegap-pipeline:<태그> .
# 집값 자동 갱신(jegap_pipeline.refresh). 코드가 <루트>/backend/pipeline/ 깊이로 루트(data · models · work)를 찾는다 → 이미지에서도 같은 깊이를 지킨다
FROM ghcr.io/astral-sh/uv:0.13.5 AS uv

FROM python:3.13.7-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*   # lightgbm
COPY --from=uv /uv /bin/uv
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3 UV_NO_CACHE=1
COPY pyproject.toml uv.lock ./
COPY backend backend
COPY packages packages
RUN uv sync --frozen --no-dev --package jegap-pipeline && rm /bin/uv
COPY models models
COPY data data
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=KST-9
# 시작 자료가 다 들어갔는지 (.dockerignore에 빠뜨리면 여기서 빌드가 멈춘다)
RUN python -c "import shutil; from pathlib import Path; from jegap_pipeline.collect.__main__ import seed; seed(Path('/tmp/seed')); shutil.rmtree('/tmp/seed'); from jegap_pipeline.capital import SEED_OOF; assert SEED_OOF.exists(); from jegap_pipeline.schools import CAPITAL_PATCH, CAPITAL_ZONES; assert CAPITAL_ZONES.exists() and CAPITAL_PATCH.exists()" \
 && mkdir -m 777 work
USER 10001
CMD ["python", "-m", "jegap_pipeline.refresh"]
