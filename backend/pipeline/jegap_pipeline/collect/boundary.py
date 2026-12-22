"""서울 구 · 법정동 경계 (화면 지도용, 모델 Feature 아님 — 웹 설계 docs/web-design.md).

출처: 국토교통부 법정구역정보 — 브이월드 2D 데이터 API `LT_C_ADSIGG_INFO`(시군구) · `LT_C_ADEMD_INFO`(읍면동 = 법정동), 라이선스 CC BY(출처 표시).
받은 응답은 data/snapshots/boundary/<날짜>/ (gitignore), 웹용으로 줄인 파일은 data/external/boundary/seoul_{gu,dong}.geojson (커밋).
행정구역이 바뀔 때만 다시 받는다: uv run python -m jegap_pipeline.collect.boundary
"""

from __future__ import annotations

import json
from datetime import date

from shapely.geometry import mapping, shape

from jegap_pipeline.collect import ROOT, get, key

URL = "https://api.vworld.kr/req/data"
LAYERS = {"gu": ("LT_C_ADSIGG_INFO", "sig_cd", ["sig_cd", "sig_kor_nm"]), "dong": ("LT_C_ADEMD_INFO", "emd_cd", ["emd_cd", "emd_kor_nm"])}
SIMPLIFY_DEG = 0.0002  # 약 20m — 서울 전체 화면(가로 약 1,000px)에서 1px ≈ 40m라 눈에 띄지 않는다
DIGITS = 5  # 좌표 소수 5자리 ≈ 1m
OUT = ROOT / "data" / "external" / "boundary"
ATTRIBUTION = "국토교통부 법정구역정보 (브이월드, CC BY)"


def fetch(layer: str, code_field: str) -> list[dict]:
    """서울(코드 11로 시작) 전체 피처 (페이지마다 1,000개)."""
    params = {"service": "data", "request": "GetFeature", "data": layer, "key": key("VWORLD_API_KEY"), "domain": "http://localhost",
              "format": "json", "attrFilter": f"{code_field}:like:11", "size": 1000, "crs": "EPSG:4326", "version": "2.0"}  # fmt: skip
    out, page = [], 1
    while True:
        res = get(URL, {**params, "page": page}).json()["response"]
        if res.get("status") != "OK":
            raise RuntimeError(f"{layer} 응답 {res.get('status')}: {res.get('error')}")
        out += res["result"]["featureCollection"]["features"]
        if page >= int(res["page"]["total"]):
            return out
        page += 1


def simplify(features: list[dict], keep: list[str]) -> dict:
    def rnd(x):
        return round(x, DIGITS) if isinstance(x, float) else [rnd(v) for v in x]

    feats = []
    for f in features:
        g = shape(f["geometry"]).simplify(SIMPLIFY_DEG, preserve_topology=True)
        m = mapping(g)
        geom = {"type": m["type"], "coordinates": rnd(m["coordinates"])}
        feats.append({"type": "Feature", "properties": {k: f["properties"][k] for k in keep}, "geometry": geom})
    return {"type": "FeatureCollection", "attribution": ATTRIBUTION, "fetched": str(date.today()), "features": feats}


def main() -> None:
    raw_dir = ROOT / "data" / "snapshots" / "boundary" / str(date.today())
    raw_dir.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (layer, code, keep) in LAYERS.items():
        feats = fetch(layer, code)
        (raw_dir / f"{layer}.json").write_text(json.dumps(feats, ensure_ascii=False), encoding="utf-8")
        small = simplify(feats, keep)
        path = OUT / f"seoul_{name}.geojson"
        path.write_text(json.dumps(small, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{name}: {len(feats)}개 → {path.relative_to(ROOT)} {path.stat().st_size / 1024:.0f}KB")


if __name__ == "__main__":
    main()
