# 빌드: 저장소 루트에서 docker build -f frontend/web/Dockerfile --build-arg VITE_VWORLD_KEY=… -t jegap-web:<태그> .
# 브이월드 키는 지도 타일 주소에 들어가 브라우저에도 보인다 (브이월드 방식) — 비밀값이 아니다
FROM node:24.21.0-slim AS build
WORKDIR /srv/frontend/web
COPY frontend/web/package.json frontend/web/package-lock.json ./
RUN npm ci
COPY data/external/boundary /srv/data/external/boundary
COPY frontend/web ./
ARG VITE_VWORLD_KEY
ENV VITE_VWORLD_KEY=$VITE_VWORLD_KEY
# 키 없이 만들면 조용히 배경지도 없는 화면이 된다 → 실패시킨다. 길이만 남겨 시험이 확인한다
RUN test -n "$VITE_VWORLD_KEY" && printf %s "$VITE_VWORLD_KEY" | wc -c > /map-key-length && npm run build

FROM nginxinc/nginx-unprivileged:1.30-alpine
COPY frontend/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /map-key-length /etc/nginx/map-key-length
COPY --from=build /srv/frontend/web/dist /usr/share/nginx/html
