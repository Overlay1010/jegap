"""data.go.kr 파일 데이터: 현재 파일 + '주기성 과거 데이터' 탭의 버전들을 받는다 (로그인 없이).

아파트 공시가격 스크립트(`notebook/v2_5year_notebook/eda/v2/05b_download_official_price.py`)와 같은 순서를 데이터셋 번호를 받게 옮겼다:
과거 목록 POST /tcs/dss/selectHistAndCsvData.do → 버전별 첨부 ID POST /tcs/dss/selectDpkDetailInfo.do (fn_fileDataDown 인자)
→ /tcs/dss/selectFileDataDownload.do → /cmm/cmm/check-limit.json → /cmm/cmm/fileDownload.do.
check-limit이 CAPTCHA를 요구하면 멈추고 브라우저에서 직접 받으라고 안내한다 (CAPTCHA는 풀지 않는다).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import requests

BASE = "https://www.data.go.kr"


def history(html: str) -> list[tuple[str, str, str]]:
    """과거 목록 조각 → [(상세 pk, 이력 번호, 이름)]."""
    rows = re.findall(r'data-public-pk="([^"]+)"\s*data-public-detail-sn="(\d+)">\s*([^<]+?)\s*<', html)
    return [(pk, sn, re.sub(r"\s+", " ", name).strip()) for pk, sn, name in rows]


def down_args(html: str) -> tuple[str, str]:
    """버전 상세 조각 → (첨부파일 ID, 파일 번호)."""
    m = re.search(r"fn_fileDataDown\('\d+', '[^']+', '([^']+)', '(\d+)'", html)
    if not m:
        raise ValueError("fn_fileDataDown 인자를 찾지 못함 (페이지 모양이 바뀌었는지 확인)")
    return m.group(1), m.group(2)


def notice_day(name: str) -> str | None:
    """'…_20260101' → '20260101'. 이름 끝이 날짜가 아니면 None (2018년 이전 형식 등)."""
    m = re.search(r"_(\d{8})$", name.strip())
    return m.group(1) if m else None


class Dataset:
    def __init__(self, pk: str):
        self.pk, self.page = pk, f"{BASE}/data/{pk}/fileData.do"
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": "Mozilla/5.0", "Referer": self.page})

    def _post(self, path: str, data: dict) -> str:
        r = self.s.post(f"{BASE}{path}", data=data, timeout=60)
        r.raise_for_status()
        return r.text

    def _file(self, detail_pk: str, atch: str, sn: str, name: str | None) -> dict:
        info = json.loads(self._post("/tcs/dss/selectFileDataDownload.do", {
            "publicDataPk": self.pk, "publicDataDetailPk": detail_pk, "atchFileId": atch, "fileDetailSn": sn, "publicDataTyCode": "PR0051"}))  # fmt: skip
        d = info["fileDataRegistVO"]
        name = name or d["dataNm"]
        return {"name": name, "day": notice_day(name), "atch_file_id": info["atchFileId"], "file_detail_sn": info["fileDetailSn"],
                "original_file_name": d["orginlFileNm"], "registered": d["registDt"][:10]}  # fmt: skip

    def versions(self) -> list[dict]:
        """현재 파일 + 과거 버전 전부."""
        page = self.s.get(self.page, timeout=60).text
        current = re.search(r'id="publicDataDetailPk"[^>]*value="([^"]+)"', page).group(1)
        out = [self._file(current, "", "1", None)]
        for pk, sn, nm in history(self._post("/tcs/dss/selectHistAndCsvData.do", {"publicDataPk": self.pk, "publicDataDetailPk": current})):
            atch, fsn = down_args(self._post("/tcs/dss/selectDpkDetailInfo.do", {"publicDataDetailPk": pk, "publicDataHistSn": sn}))
            out.append(self._file(pk, atch, fsn, nm))
        return out

    def download(self, v: dict, folder: Path) -> Path:
        """원본을 그대로 `<folder>/<첨부 ID>_<번호>`로 받는다 (있으면 다시 받지 않음). ZIP인지 CSV인지는 부르는 쪽이 본다."""
        path = folder / f"{v['atch_file_id']}_{v['file_detail_sn']}"
        if path.exists():
            return path
        limit = json.loads(self._post("/cmm/cmm/check-limit.json", {"atchFileId": v["atch_file_id"], "fileDetailSn": v["file_detail_sn"]}))
        if limit.get("needCaptcha"):
            raise RuntimeError(f"data.go.kr 다운로드 한도(CAPTCHA) — 브라우저에서 {self.page} → '{v['name']}'을 받아 {path}로 저장한 뒤 다시 실행")
        part = path.with_suffix(".part")
        url = f"{BASE}/cmm/cmm/fileDownload.do?atchFileId={v['atch_file_id']}&fileDetailSn={v['file_detail_sn']}&dataNm=file"
        with self.s.get(url, stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(part, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
        part.rename(path)  # 다 받은 뒤에만 이름을 바꾼다 → 중간에 끊긴 파일을 완성본으로 착각하지 않는다
        return path
