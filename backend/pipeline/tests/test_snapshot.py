"""월 보관: 지난달 판을 이번 달 것으로 저장하지 않는다. 네트워크 없이."""

import json
import tarfile
import zipfile
from io import BytesIO

import pandas as pd
import pytest
from jegap_pipeline import snapshot
from jegap_pipeline.collect import capital


@pytest.fixture
def box(monkeypatch, tmp_path):
    """가짜 수집: source[자료] = 표. 예외를 넣으면 그 자료가 실패한다."""
    source = {k: pd.DataFrame({"pk": ["1", "2"], "값": [k, "가"]}) for k in snapshot.KINDS}
    asked, told = [], []

    def collect(kind, folder, month):
        asked.append(kind)
        if isinstance(source[kind], Exception):
            raise source[kind]
        source[kind].to_parquet(folder / "a.parquet", index=False)

    monkeypatch.setattr(snapshot, "OUT", tmp_path / "snapshots")
    monkeypatch.setattr(snapshot, "RAW", tmp_path / "raw")
    monkeypatch.setattr(snapshot, "collect", collect)
    monkeypatch.setattr(snapshot, "tell", told.append)
    return source, asked, told, tmp_path


@pytest.mark.parametrize(
    ("day", "month"),
    [
        ("2027-01-20", "2027-01"),
        ("2027-01-31", "2027-01"),
        ("2027-02-12", "2027-01"),  # 서버가 꺼져 있다 늦게 켜짐 → 아직 지난달 몫. 이번 달 몫은 20일부터
        ("2027-01-01", "2026-12"),
        ("2027-03-01", "2027-02"),
    ],
)
def test_month_changes_on_the_20th(day, month):
    assert snapshot.month_of(pd.Timestamp(day)) == month


def test_first_run_keeps_every_kind_and_second_run_asks_nothing(box):
    _, asked, told, tmp = box
    assert snapshot.run(pd.Timestamp("2027-01-20"))
    out = tmp / "snapshots/2027-01"
    assert {p.name for p in out.iterdir()} == {f"{k}{e}" for k in snapshot.KINDS for e in (".json", ".tar.gz")}
    with tarfile.open(out / "title.tar.gz") as t:
        assert "./a.parquet" in t.getnames()
    assert json.loads((out / "title.json").read_text(encoding="utf-8"))["rows"] == 2
    assert len(told) == 1
    assert not list((tmp / "raw/2027-01").iterdir())
    asked.clear()
    assert snapshot.run(pd.Timestamp("2027-01-21"))
    assert asked == [] and len(told) == 1


def test_last_months_edition_is_asked_again_until_it_changes(box):
    source, asked, told, tmp = box
    snapshot.run(pd.Timestamp("2027-01-20"))
    told.clear()
    asked.clear()
    assert snapshot.run(pd.Timestamp("2027-02-20"))
    out = tmp / "snapshots/2027-02"
    assert not (out / "title.json").exists()
    assert json.loads((out / "subway.json").read_text(encoding="utf-8"))["same_as"] == "2027-01"  # 늘 지금 것이라 같으면 정말 같은 것
    assert not (out / "subway.tar.gz").exists()
    assert not any("새 판이 아직" in t for t in told)
    source["title"] = pd.DataFrame({"pk": ["1", "2", "3"]})
    asked.clear()
    snapshot.run(pd.Timestamp("2027-02-21"))
    assert set(asked) == snapshot.EDITIONS
    assert (out / "title.tar.gz").exists()
    snapshot.run(pd.Timestamp("2027-02-28"))  # 마지막 날까지 안 바뀌면 알린다
    assert "새 판이 아직" in told[-1] and "인허가" in told[-1] and "표제부" not in told[-1].replace("총괄표제부", "")


def test_one_failure_does_not_stop_the_others_and_is_told(box):
    source, asked, told, tmp = box
    source["kapt"] = RuntimeError("서버 오류")
    assert not snapshot.run(pd.Timestamp("2027-01-20"))
    assert asked == snapshot.KINDS
    assert "서버 오류" in told[-1]
    assert not (tmp / "snapshots/2027-01/kapt.json").exists()
    assert (tmp / "raw/2027-01/kapt").exists()  # 다음 날 이어 받는다


def test_shrunken_source_is_not_kept(box):
    source, _, told, tmp = box
    source["title"] = pd.DataFrame({"pk": [str(i) for i in range(100)]})
    snapshot.run(pd.Timestamp("2027-01-20"))
    source["title"] = pd.DataFrame({"pk": [str(i) for i in range(90)]})
    assert not snapshot.run(pd.Timestamp("2027-02-20"))
    assert "100" in told[-1] and "90" in told[-1]
    assert not (tmp / "snapshots/2027-02/title.json").exists()
    assert not (tmp / "raw/2027-02/title").exists()  # 덜 온 것을 이어 쓰지 않는다


def test_old_raw_files_are_removed(box):
    *_, tmp = box
    (tmp / "raw/2026-12/title").mkdir(parents=True)
    snapshot.run(pd.Timestamp("2027-01-20"))
    assert not (tmp / "raw/2026-12").exists()


def test_seoul_towns_include_closed_and_unlisted_codes():
    t = pd.DataFrame([("1111010100", "존재"), ("1168010200", "폐지"), ("1111000000", "존재"), ("4182025000", "존재")], columns=["법정동코드", "폐지여부"])
    assert capital.towns(t, closed=True, sido=("11",)) == ["1111010100", "1168010200"]


def test_finish_gives_up_after_the_given_rounds(monkeypatch, tmp_path):
    rounds = []
    monkeypatch.setattr(capital.time, "sleep", lambda s: None)
    monkeypatch.setattr(capital, "sweep", lambda *a: rounds.append(1) or ["1111010100"])
    with pytest.raises(RuntimeError, match="title"):
        capital.finish("title", ["1111010100"], tmp_path, tries=3)
    assert len(rounds) == 3


def test_missing_key_fails_at_once(monkeypatch, tmp_path):
    def no_key(name):
        raise KeyError(f"{name} 없음")

    monkeypatch.setattr(snapshot, "key", no_key)
    monkeypatch.setattr(capital, "lawd_codes", lambda folder: pytest.fail("키가 없는데 받기 시작함"))
    with pytest.raises(KeyError, match="DATA_GO_KR_API_KEY"):
        snapshot.collect("title", tmp_path, "2027-01")


class Reply:
    def __init__(self, text="", content=b""):
        self.text, self.content = text, content

    def raise_for_status(self):
        pass


def test_every_listed_redevelopment_file_is_saved(monkeypatch, tmp_path):
    row = """<span title="★(26년 {m}월기준) 서울시 정비사업 추진현황.xlsx" onclick="javascript:downloadFile('{n}');">이름</span>"""
    buf = BytesIO()
    zipfile.ZipFile(buf, "w").close()
    asked = []
    monkeypatch.setattr(snapshot, "get", lambda *a, **k: Reply(row.format(m=6, n=2) + row.format(m=3, n=1)))
    monkeypatch.setattr(snapshot.requests, "post", lambda url, data, **k: asked.append(data["seq"]) or Reply(content=buf.getvalue()))
    snapshot.collect("jeongbi", tmp_path, "2027-01")
    assert sorted(asked) == ["1", "2"]
    assert {p.name for p in tmp_path.iterdir()} == {f"★(26년 {m}월기준) 서울시 정비사업 추진현황.xlsx" for m in (3, 6)}


def test_redevelopment_page_or_file_that_changed_shape_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot, "get", lambda *a, **k: Reply("점검 중"))
    with pytest.raises(RuntimeError, match="정비사업"):
        snapshot.collect("jeongbi", tmp_path, "2027-01")
    monkeypatch.setattr(snapshot, "get", lambda *a, **k: Reply("""title="가.xlsx" onclick="javascript:downloadFile('1');" """))
    monkeypatch.setattr(snapshot.requests, "post", lambda *a, **k: Reply(content=b"<html>"))
    with pytest.raises(RuntimeError, match="엑셀"):
        snapshot.collect("jeongbi", tmp_path, "2027-01")
    assert not list(tmp_path.iterdir())


def test_latest_school_zones_keep_the_name_the_service_looks_for(monkeypatch, tmp_path):
    names = {"15159265": ("초등학교통학구역", ".zip"), "15159264": ("중학교학교군", ".zip"), "15159266": ("학교학구도연계정보", ".csv")}

    class Dataset:
        def __init__(self, pk):
            self.name, self.ext = names[pk]

        def versions(self):
            return [{"name": f"{self.name}_{d}", "original_file_name": f"파일{self.ext}"} for d in ("20260920", "20260320")]

        def download(self, v, folder):
            (folder / "FILE_1").write_text(v["name"], encoding="utf-8")
            return folder / "FILE_1"

    monkeypatch.setattr(snapshot.datago, "Dataset", Dataset)
    snapshot.collect("schoolzone", tmp_path, "2027-01")
    assert {p.name for p in tmp_path.iterdir()} == {f"{n}_20260920{e}" for n, e in names.values()}
