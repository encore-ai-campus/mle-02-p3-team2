"""공식 출처에서 원본을 내려받아 data/raw 에 보존한다. 이미 있는 파일은 다시 받지 않는다.

단계: files(공공데이터·UN 연계표) -> cases(CLIP 품목분류 사례) -> psr(FTA 포털 원산지결정기준)
psr 은 전처리에서 대상 HS6 를 정한 뒤 실행한다 (data/processed/target_hs6.csv).
"""

import hashlib
import json
import sys
import time
from datetime import datetime

import pandas as pd
import requests

from poc_config import CANDIDATE_HEADINGS, PROCESSED, RAW, read_csv, write_csv

UA = {"User-Agent": "Mozilla/5.0 (research-poc)"}
DELAY = 0.7                                                     # 공공 사이트 부담을 줄이는 요청 간격(초)

PUBLIC_DATA = {
    "hs_code_kr.xlsx": ("15049722", "uddi:a51a7d76-0b1c-4efe-a0f9-a10dcdf12669"),
    "hs_unit_names.xlsx": ("15130660", "uddi:9794bf60-75e4-4807-a878-9ded8a06bf34"),
    "country_tariffs.zip": ("15051176", "uddi:a31d0ac5-bd1e-4b8f-8db2-a9959c63d5fe"),
}
UN_BASE = "https://unsdsna.azure-api.net/files/static/classification_docs/Econ/tables/"
UN_FILES = {f"un_hs2022_to_hs{v}.xlsx": f"{UN_BASE}HS2022toHS{v}ConversionAndCorrelationTables.xlsx"
            for v in ("2017", "2012", "2007")}
CLIP = "https://unipass.customs.go.kr/clip/prlstclsfsrch/"
PSR = "https://www.customs.go.kr/ftaportalkor/ad/ftaTrtyPsr/"


def log_download(name: str, url: str, content: bytes) -> None:
    """다운로드 이력 누적 (파일명, URL, 크기, SHA-256, 시각)."""
    path = RAW / "download_log.csv"
    row = pd.DataFrame([{"file": name, "url": url, "bytes": len(content),
                         "sha256": hashlib.sha256(content).hexdigest(),
                         "downloaded_at": datetime.now().isoformat(timespec="seconds")}])
    old = read_csv(path) if path.exists() else pd.DataFrame()
    write_csv(pd.concat([old, row.astype(str)]), path)


def save(name: str, url: str, content: bytes) -> None:
    (RAW / name).parent.mkdir(parents=True, exist_ok=True)
    (RAW / name).write_bytes(content)
    log_download(name, url, content)
    print(f"saved {name} {len(content):,} bytes")


def collect_files() -> None:
    session = requests.Session()
    session.headers.update(UA)
    for name, (pk, detail_pk) in PUBLIC_DATA.items():
        if (RAW / name).exists():
            continue
        page = f"https://www.data.go.kr/data/{pk}/fileData.do"
        session.get(page, timeout=60)
        info = session.post("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do",
                            data={"publicDataPk": pk, "publicDataDetailPk": detail_pk, "atchFileId": "",
                                  "fileDetailSn": "1", "publicDataTyCode": "PR0051"},
                            headers={"Referer": page, "X-Requested-With": "XMLHttpRequest"}, timeout=60).json()
        file = session.get("https://www.data.go.kr/cmm/cmm/fileDownload.do",
                           params={"atchFileId": info["atchFileId"], "fileDetailSn": info["fileDetailSn"]},
                           headers={"Referer": page}, timeout=600)
        file.raise_for_status()
        save(name, page, file.content)
    for name, url in UN_FILES.items():
        if (RAW / name).exists():
            continue
        response = session.get(url, timeout=120)
        response.raise_for_status()
        save(name, url, response.content)


def collect_cases(per_heading_pages: int = 3, page_size: int = 100) -> None:
    """후보 호별 국내 품목분류사례 목록(시행일 내림차순)."""
    session = requests.Session()
    session.headers.update(UA | {"X-Requested-With": "XMLHttpRequest"})
    session.get(CLIP + "openULS0203002S.do", timeout=60)
    base = {k: "" for k in ("rrdcNo", "sortColm", "sortOrdr", "atntSrchTp", "docId", "scrnId", "reffNo", "stDt",
                            "edDt", "cmdtNm", "cmdtDesc", "dtrmRsnCn", "srwr", "orderColumns")}
    base |= {"srchYn": "Y", "scrnTp": "WDTH", "prlstClsfCaseTpcd": "01"}
    for heading in CANDIDATE_HEADINGS:
        name = f"clip/list_{heading}.json"
        if (RAW / name).exists():
            continue
        items, total = [], 0
        for page in range(1, per_heading_pages + 1):
            time.sleep(DELAY)
            data = session.post(CLIP + "retrieveDmstPrlstClsfCaseLst2.do",
                                data=base | {"dtrmHsSgn": heading, "pageIndex": page, "pageUnit": page_size,
                                             "pagePerRecord": page_size, "initPageIndex": page},
                                timeout=60).json()["uls_dmst"]
            total = int(data["thisTotalCount"] or 0)
            items += data["itemList"]
            if len(items) >= total:
                break
        save(name, CLIP + "retrieveDmstPrlstClsfCaseLst2.do",
             json.dumps({"total": total, "items": items}, ensure_ascii=False).encode("utf-8"))


def collect_case_details() -> None:
    """선정된 사례의 상세 화면(전체 물품설명·결정사유)."""
    session = requests.Session()
    session.headers.update(UA | {"X-Requested-With": "XMLHttpRequest"})
    session.get(CLIP + "openULS0203002S.do", timeout=60)
    for case_no in read_csv(PROCESSED / "target_cases.csv")["case_id"]:
        name = f"clip/detail_{case_no}.html"
        if (RAW / name).exists():
            continue
        time.sleep(DELAY)
        response = session.post(CLIP + "retrieveDmstPrlstClsfCaseDtl.do", data={"rrdcNo": case_no}, timeout=60)
        response.raise_for_status()
        save(name, CLIP + "retrieveDmstPrlstClsfCaseDtl.do", response.content)


def collect_psr() -> None:
    """대상 HS6 별 협정 원산지결정기준 조회 결과(HTML)와 협정별 HS 버전 안내 화면."""
    if not (RAW / "fta_status.html").exists():
        url = "https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3310&cntntsId=986"
        save("fta_status.html", url, requests.get(url, headers=UA, timeout=60).content)
    if not (RAW / "psr/index.html").exists():
        save("psr/index.html", PSR + "psr.do", requests.get(PSR + "psr.do", headers=UA, timeout=60).content)
    for hs6 in read_csv(PROCESSED / "target_hs6.csv")["hs6"]:
        name = f"psr/{hs6}.html"
        if (RAW / name).exists():
            continue
        time.sleep(DELAY)
        response = requests.post(PSR + "psrDataInfo.do",
                                 data={"searchType": "01", "searchValue": hs6, "txrtType": "ALL"},
                                 headers=UA | {"X-Requested-With": "XMLHttpRequest"}, timeout=90)
        response.raise_for_status()
        save(name, PSR + "psrDataInfo.do", response.content)


if __name__ == "__main__":
    steps = {"files": collect_files, "cases": collect_cases, "details": collect_case_details, "psr": collect_psr}
    for step in sys.argv[1:] or ["files", "cases"]:
        steps[step]()
