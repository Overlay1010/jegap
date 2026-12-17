#!/usr/bin/env bash
# Argo CD에 "main을 보고 스스로 배포하라"고 등록한다. 처음 한 번, 그리고 주소 · 인증서 · 비밀값이 바뀌었을 때만 — 새 버전은 main에 push하면 된다
# 사용: remote.sh <ubuntu@주소> bash infrastructure/scripts/deploy.sh <주소 이름>
# 인증서는 기본이 시험용. 성공을 본 뒤 ISSUER=letsencrypt 로 다시. 되돌리기: main에서 그 커밋을 git revert 하고 push
set -euo pipefail
export MSYS_NO_PATHCONV=1
HOST=${1:?주소 이름}; ISSUER=${ISSUER:-letsencrypt-staging}; REPO=${REPO:-https://github.com/Overlay1010/jegap.git}   # REPO는 연습용
[[ $HOST == *.* ]] || { echo "주소 이름이 아닙니다: $HOST" >&2; exit 1; }
app() { kubectl -n argocd get application jegap -o "jsonpath=$1"; }
# 비밀값이 바뀌었으면 그것을 쓰는 파드가 다시 뜨게
rev=$(kubectl -n jegap get secret jegap-secrets -o 'jsonpath={.metadata.resourceVersion}')
# 이미지 태그 = main의 커밋. 주소는 공개 저장소에 적지 않으려고 여기서 넘긴다
kubectl apply -f - <<Y
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: { name: jegap, namespace: argocd }
spec:
  project: default
  source:
    repoURL: $REPO
    targetRevision: main
    path: infrastructure/helm/jegap
    helm:
      valueFiles: [values-prod.yaml]
      parameters:
        - { name: image.tag, value: \$ARGOCD_APP_REVISION }
        - { name: host, value: $HOST }
        - { name: tls.issuer, value: $ISSUER }
        - { name: secretsRev, value: "$rev", forceString: true }
  destination: { server: https://kubernetes.default.svc, namespace: jegap }
  syncPolicy:
    automated: { prune: true, selfHeal: true }
    retry: { limit: -1, refresh: true }   # 실패하면 그때의 최신 main으로 계속 다시 — 기본값은 실패한 커밋만 5번 되풀이한다
Y
# 예전에 helm으로 올린 서버면 그 기록을 지운다 — 남겨 두면 helm rollback이 Argo CD와 싸운다 (서비스는 그대로다)
kubectl -n jegap delete secret -l owner=helm >/dev/null
for _ in $(seq 1 100); do   # 방금 넘긴 값까지 맞춰졌는지
  [ "$(app '{.status.sync.status}')" = Synced ] && [ "$(app '{.status.sync.comparedTo.source}')" = "$(app '{.spec.source}')" ] && break; sleep 3
done
[ "$(app '{.status.sync.status}')" = Synced ] || { echo "아직 배포되지 않았습니다: $(app '{.status.conditions[*].message} {.status.operationState.message}')" >&2; exit 1; }
kubectl -n jegap rollout status statefulset/postgres --timeout=300s
kubectl -n jegap rollout status deploy/web --timeout=300s; kubectl -n jegap rollout status deploy/ai --timeout=300s
if [ "$(kubectl -n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc "select to_regclass('serving.serving_current') is null" | tr -d '\r')" = t ]; then
  echo "DB가 비어 있습니다 — 다음: db-load.sh <파일> (그 전에는 analysis가 준비되지 않는 것이 정상)"
else kubectl -n jegap rollout status deploy/analysis --timeout=300s; fi
