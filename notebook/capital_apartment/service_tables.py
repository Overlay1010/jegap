"""경기 · 인천 서비스가 읽는 중간 표 만들기 → data/capital (커밋). 거의 안 바뀌는 재료만 — 원본 스냅숏은 커서 저장소에 없다.

    python notebook/capital_apartment/service_tables.py

같은 계산을 두 벌로 두지 않으려고 노트북 02 · 04와 capital_officetel/01의 코드 칸을 그대로 실행하고 결과만 저장한다.
다시 만들 때: 공시가격(4월 말) · 오피스텔 기준시가(3월) · 건축물대장과 정비사업(분기) · 학교 통계(6월) · 상가정보(분기)를 새로 받아 노트북을 다시 돌린 뒤.
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import matplotlib
import pandas as pd
from apt_core.features import academy
from apt_core.features import complex as cx
from jegap_pipeline.collect import ROOT

matplotlib.use("Agg")
HERE, OUT = ROOT / "notebook" / "capital_apartment", ROOT / "data" / "capital"
BOOKS = {"02_deal_features.ipynb": [1, 3, 7, 11, 12], "04_building.ipynb": [1, 3, 5, 7, 11, 13, 17, 19], "../capital_officetel/01_data.ipynb": [1, 5, 6]}


def run(name: str) -> dict:
    """노트북 코드 칸을 차례로 실행한 뒤의 변수들."""
    cells, space = json.loads((HERE / name).read_text(encoding="utf-8"))["cells"], {}
    for i in BOOKS[name]:
        exec(compile("".join(cells[i]["source"]), f"{name}[{i}]", "exec"), space)
    return space


def apartment_lots(snap) -> set[str]:
    """건축물대장에 세대가 있고 5층 이상이거나 용도에 '아파트'라고 적힌 지번."""

    def one(path):
        d = pd.read_parquet(path)
        if d.empty:
            return set()
        n = lambda c: pd.to_numeric(d[c], errors="coerce").fillna(0)  # noqa: E731
        return set(cx._lot_key(d)[n("hhldCnt").gt(0) & (n("grndFlrCnt").ge(5) | d["etcPurps"].str.contains("아파트", na=False))])

    with ThreadPoolExecutor(4) as pool:
        return set().union(*pool.map(one, sorted((snap / "title").glob("*.parquet"))))


def save(d: pd.DataFrame, name: str, **how) -> None:
    d.reset_index(drop=True).to_parquet(OUT / f"{name}.parquet", index=False, **how)


def officetel() -> None:
    """오피스텔: 기준시가(2020 ~, 지금 동 코드로) · 2016 ~ 2020 매매 · 좌표 · (시군구, 동 이름) → 동 코드."""
    c = run("../capital_officetel/01_data.ipynb")
    price = c["price"].sort_values(["연도", "법정동코드", "번지", "호", "층", "면적키"], kind="stable")
    price.loc[price["연도"].lt(price["연도"].max()), ["전용", "공유"]] = float("nan")  # 건물 정보는 최근 고시분만 쓴다
    save(price, "offi_price", compression="zstd")
    keep = ["건물", "구", "계약일", "거래금액", "면적", "면적키", "층", "거래유형", "㎡당", "기준시가㎡당"]
    save(c["past"][keep], "offi_past", compression="zstd")
    save(c["geo"], "offi_coords")
    save(pd.DataFrame([(*k, v) for k, v in c["DONG"].items() if k[1]], columns=["sggCd", "umdNm", "법정동코드"]), "offi_town")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    officetel()
    b = run("04_building.ipynb")
    save(b["zone_of"], "rebuild_zone")
    a = run("02_deal_features.ipynb")
    T, xy = a["T"], a["xy"]
    one = T.drop_duplicates("단지일련번호", keep="last")[["단지일련번호", "lot"]]
    one = one.assign(위도=one["단지일련번호"].map(xy["lat"]).astype(float), 경도=one["단지일련번호"].map(xy["lon"]).astype(float))
    one = one.merge(b["attrs"][cx.ATTR_COLUMNS], left_on="단지일련번호", right_index=True, how="left", validate="one_to_one")
    save(one.merge(a["mix"].drop_duplicates("단지일련번호"), on="단지일련번호", how="left", validate="one_to_one"), "complex")
    # 공시가격은 아직 거래가 없는 아파트의 지번까지 담는다 → 처음 거래된 단지에도 바로 붙는다 (2026년에 처음 거래된 162곳의 지번 가운데 91%)
    lots = set(one["lot"]) | apartment_lots(a["SNAP"])
    for name in ("price_lot", "price_band"):
        save(a[name][a[name]["lot"].isin(lots)], name)
    mixes, left = [], lots
    for year in range(2026, 2019, -1):  # 필지마다 가장 최근 공시연도의 면적 구성
        u = a["official"](year)[0]
        mine = pd.DataFrame({"lot": sorted(left & set(u["lot"]))})
        m = cx.unit_mix(u, mine.assign(단지일련번호=mine["lot"])).rename(columns={"단지일련번호": "lot"}).dropna(subset=["전용_중위"])
        mixes, left = [*mixes, m], left - set(m["lot"])
    save(pd.concat(mixes), "mix_lot")
    save(a["st"], "stations")
    save(a["entr"], "entrances")
    save(a["stores"], "stores")
    gu = a["lawd"][a["lawd"]["법정동코드"].str.fullmatch(r"\d{5}0{5}") & ~a["lawd"]["법정동코드"].str.endswith("0" * 8)]
    save(gu.assign(있음=gu["폐지여부"].eq("존재"))[["법정동코드", "이름", "있음"]], "gu")  # 없어진 시군구도 (옛 통계의 이름)

    snap = a["SNAP"]
    codes = [c for group in academy.ACADEMY_GROUPS.values() for c in group]
    edu = pd.concat([pd.read_parquet(p).assign(기준월=p.stem) for p in sorted((snap / "academy").glob("*.parquet"))], ignore_index=True)
    keep = ["상권업종소분류코드", "시군구명", "행정동명", "위도", "경도", "기준월"]
    save(edu.loc[edu["상권업종소분류코드"].isin(codes), keep].astype({"위도": float, "경도": float}), "academy")
    shutil.copy2(snap / "schools" / "table.parquet", OUT / "schools.parquet")
    shutil.copy2(snap / "zones" / "zones_gg_ic.csv", OUT / "permit_zones.csv")
    for name in ("supply_official", "unsold"):
        shutil.copy2(snap / "features" / f"{name}.parquet", OUT / f"{name}.parquet")
    for p in sorted(OUT.iterdir()):
        print(f"{p.name:28} {p.stat().st_size / 1e6:6.2f}MB", len(pd.read_parquet(p)) if p.suffix == ".parquet" else "")


if __name__ == "__main__":
    main()
