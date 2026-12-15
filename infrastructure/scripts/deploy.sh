#!/usr/bin/env bash
# 이미지 판 하나를 서버에 올린다. 사용: remote.sh <ubuntu@주소> bash infrastructure/scripts/deploy.sh <git SHA> <주소 이름>
# 인증서는 기본이 시험용. 성공을 본 뒤 ISSUER=letsencrypt 로 다시. 되돌리기: remote.sh … helm rollback jegap -n jegap
set -euo pipefail
export MSYS_NO_PATHCONV=1
SHA=${1:?git SHA (이미지 태그)}; HOST=${2:?주소 이름}; ISSUER=${ISSUER:-letsencrypt-staging}
D=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })
# 비밀값이 바뀌었으면 그것을 쓰는 파드가 다시 뜨게
rev=$(kubectl -n jegap get secret jegap-secrets -o 'jsonpath={.metadata.resourceVersion}')
helm upgrade --install jegap "$D/helm/jegap" -n jegap -f "$D/helm/jegap/values-prod.yaml" --set image.tag="$SHA" --set host="$HOST" --set tls.issuer="$ISSUER" --set-string secretsRev="$rev" >/dev/null
kubectl -n jegap rollout status statefulset/postgres --timeout=300s
kubectl -n jegap rollout status deploy/web --timeout=300s; kubectl -n jegap rollout status deploy/ai --timeout=300s
if [ "$(kubectl -n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc "select to_regclass('serving.serving_current') is null" | tr -d '\r')" = t ]; then
  echo "DB가 비어 있습니다 — 다음: db-load.sh <파일> (그 전에는 analysis가 준비되지 않는 것이 정상)"
else kubectl -n jegap rollout status deploy/analysis --timeout=300s; fi
