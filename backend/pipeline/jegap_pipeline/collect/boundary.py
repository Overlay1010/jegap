"""서울 · 경기 · 인천 시군구 · 법정동(읍면동) 경계 (화면 지도용, 모델 Feature 아님 — 웹 설계 docs/web-design.md).

출처: 국토교통부 법정구역정보 — 브이월드 2D 데이터 API `LT_C_ADSIGG_INFO`(시군구) · `LT_C_ADEMD_INFO`(읍면동 = 법정동), 라이선스 CC BY(출처 표시).
받은 응답은 data/snapshots/boundary/<날짜>/ (gitignore), 웹용으로 줄인 파일은 data/external/boundary/{seoul,gyeonggi,incheon}_{gu,dong}.geojson (커밋).
행정구역이 바뀔 때만 다시 받는다: uv run python -m jegap_pipeline.collect.boundary gyeonggi incheon (지역을 안 적으면 전부)
"""

from __future__ import annotations

import json
import sys
from datetime import date

from shapely.geometry import MultiPolygon, mapping, shape
from shapely.ops import unary_union

from jegap_pipeline.collect import ROOT, get, key

URL = "https://api.vworld.kr/req/data"
AREAS = {"seoul": "11", "gyeonggi": "41", "incheon": "28"}  # 법정동 코드 앞 두 자리
LAYERS = {"gu": ("LT_C_ADSIGG_INFO", "sig_cd", ["sig_cd", "sig_kor_nm"]), "dong": ("LT_C_ADEMD_INFO", "emd_cd", ["emd_cd", "emd_kor_nm"])}
SIMPLIFY_DEG = 0.0002  # 약 20m — 서울 전체 화면(가로 약 1,000px)에서 1px ≈ 40m라 눈에 띄지 않는다
DIGITS = 5  # 좌표 소수 5자리 ≈ 1m
# 경기 · 인천 시군구 선은 서울 첫 화면에서도 함께 받는다 → 약 40m · 소수 4자리로 (압축 207KB → 102KB, 2026-12-29)
COARSE = {("gyeonggi", "gu"): (0.0004, 4), ("incheon", "gu"): (0.0004, 4)}
OUT = ROOT / "data" / "external" / "boundary"
SEAM_DEG = 0.0006  # 약 60m — 옆 시도와 맞닿은 선에서 메우거나 잘라 낼 폭 (따로 줄인 두 선의 오차 20m + 40m)
ATTRIBUTION = "국토교통부 법정구역정보 (브이월드, CC BY)"


def fetch(layer: str, code_field: str, prefix: str) -> list[dict]:
    """코드가 prefix로 시작하는 전체 피처 (페이지마다 1,000개)."""
    params = {"service": "data", "request": "GetFeature", "data": layer, "key": key("VWORLD_API_KEY"), "domain": "http://localhost",
              "format": "json", "attrFilter": f"{code_field}:like:{prefix}", "size": 1000, "crs": "EPSG:4326", "version": "2.0"}  # fmt: skip
    out, page = [], 1
    while True:
        res = get(URL, {**params, "page": page}).json()["response"]
        if res.get("status") != "OK":
            raise RuntimeError(f"{layer} 응답 {res.get('status')}: {res.get('error')}")
        out += res["result"]["featureCollection"]["features"]
        if page >= int(res["page"]["total"]):
            return out
        page += 1


def simplify(features: list[dict], keep: list[str], deg: float = SIMPLIFY_DEG, digits: int = DIGITS) -> dict:
    def rnd(x):
        return round(x, digits) if isinstance(x, float) else [rnd(v) for v in x]

    feats = []
    for f in features:
        g = shape(f["geometry"]).simplify(deg, preserve_topology=True)
        m = mapping(g)
        geom = {"type": m["type"], "coordinates": rnd(m["coordinates"])}
        feats.append({"type": "Feature", "properties": {k: f["properties"][k] for k in keep}, "geometry": geom})
    return {"type": "FeatureCollection", "attribution": ATTRIBUTION, "fetched": str(date.today()), "features": feats}


def meet(features: list[dict], fixed) -> list[dict]:
    """옆 시도(fixed)와 맞닿은 선을 fixed의 선 그대로 맞춘다. 따로 줄인 두 선이 어긋나 가까이 보면 두 줄이었다 (2026-12-30)."""
    seam, shapes = fixed.buffer(SEAM_DEG), [shape(f["geometry"]).buffer(0) for f in features]
    out = []
    for i, (f, g) in enumerate(zip(features, shapes, strict=True)):
        if g.intersects(seam):
            gap = g.buffer(SEAM_DEG).intersection(seam).difference(unary_union([x for j, x in enumerate(shapes) if j != i]))
            g = g.union(gap).difference(fixed)
            parts = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > SEAM_DEG**2]  # 부스러기는 버린다
            g = parts[0] if len(parts) == 1 else MultiPolygon(parts)
        m = json.loads(json.dumps(mapping(g)), parse_float=lambda x: round(float(x), DIGITS))
        out.append(f | {"geometry": m})
    return out


def main(areas: list[str]) -> None:
    raw_dir = ROOT / "data" / "snapshots" / "boundary" / str(date.today())
    raw_dir.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for area, (name, (layer, code, keep)) in ((a, x) for a in areas for x in LAYERS.items()):
        feats = fetch(layer, code, AREAS[area])
        (raw_dir / f"{layer}_{area}.json").write_text(json.dumps(feats, ensure_ascii=False), encoding="utf-8")
        small = simplify(feats, keep, *COARSE.get((area, name), ()))
        if name == "gu" and area != "seoul":  # 서울 → 경기 → 인천 차례로 앞 시도의 선에 맞춘다
            done = [json.loads((OUT / f"{a}_gu.geojson").read_text(encoding="utf-8")) for a in list(AREAS)[: list(AREAS).index(area)]]
            small["features"] = meet(small["features"], unary_union([shape(f["geometry"]).buffer(0) for d in done for f in d["features"]]))
        path = OUT / f"{area}_{name}.geojson"
        path.write_text(json.dumps(small, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{area} {name}: {len(feats)}개 → {path.relative_to(ROOT)} {path.stat().st_size / 1024:.0f}KB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(AREAS))
