"""관세청_세관장확인대상물품(GW) API 로 HS 10자리마다 수입·수출 요건을 받아 파일로만 남깁니다 (기본 동작, DB 쓰기 없음).

원천: 공공데이터포털 15101589 (이용허락범위 제한 없음) https://www.data.go.kr/data/15101589/openapi.do
인증키: 저장소 루트 .env 의 KCS_CONFIRM_ITEM_API_KEY (없으면 DATA_GO_KR_SERVICE_KEY). 키는 화면·로그·파일 어디에도 쓰지 않는다.
저장 폴더 기본값: research/trade_compliance_assistant/data/raw/open/kr_customs_confirm

실행 위치: 프로젝트 루트 (사용자 PC)
  uv run python -m trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm --probe 8519811000
      -> API 1번: 응답의 항목 이름과 값(키 제외)을 보여 주고 응답 원문과 함께 <저장 폴더>/probe/ 에 남긴다
  ... collect_customs_confirm --probe-list
      -> API 1번: HS 없이 목록을 한 번에 주는지(전체 건수) 보고 <저장 폴더>/probe/ 에 남긴다
  ... collect_customs_confirm --probe 8519 --probe-rows 1000   (앞자리 2·4·6자리로 여러 번호가 한 번에 오는지)
      -> distinct_hs(받은 번호 종류 수)·rows·total 을 본다. 된다면 --prefix-len 4 로 앞자리 단위 수집
  ... collect_customs_confirm --plan
      -> 조회할 HS 10자리 수, 이미 파일에 있는 수, 오늘 부를 호출 수만 보여 준다 (API 호출 없음)
  ... collect_customs_confirm [--max-calls 9500] [--hs-file 목록.txt] [--list | --prefix-len 4] [--rows 1000]
      -> 기본: API 결과를 파일로만 남긴다: <저장 폴더>/items.jsonl·checks.csv·manifest.json·samples/
         HS 목록은 Oracle 관세율표(KOR 10자리)에서 읽기만 하거나 --hs-file 로 준다
         하루 상한 전에 멈추고, 다음 날 같은 명령이면 checks.csv 에 정상으로 남은 번호는 건너뛰고 이어서 한다

DB 적재는 이 파일이 아니라 load_customs_confirm 이 한다 (테이블 TCA_CSTM_CFRM·TCA_CSTM_CFRM_CHK, DDL 150·153).

같은 번호를 다시 조회하면 checks.csv·items.jsonl 에 새 줄이 붙는다. 읽을 때는 번호마다 마지막 기록을 쓴다. 요건이 0건인 번호도 조회 기록에 남긴다.
items.jsonl 에는 응답 항목을 그대로 남긴다 (2026-12-22 확인한 항목: aplyStrtDt, bfhnAffcRtmTpcd, dcerCfrmLworCd·Nm, hsSgn, reqApreIttCd·Nm, reqCfrmIstmNm).
"""

import argparse                                                                                       # 실행 모드 인자
import json                                                                                           # 응답 항목을 JSON 으로 보관·로그 출력
import os                                                                                             # 인증키 환경 변수
import re                                                                                             # HS 10자리 확인과 키 가리기
import time                                                                                           # 초당 호출 간격
import urllib.error                                                                                   # HTTP 오류 구분
import urllib.parse                                                                                   # 질의 문자열 만들기
import urllib.request                                                                                 # API 호출
import http.client                                                                                    # 서버가 응답 없이 끊는 경우(RemoteDisconnected)
import csv                                                                                            # 조회 기록 파일
import datetime                                                                                       # 수집 시각
import subprocess                                                                                     # 수집한 코드의 커밋 (manifest)
import xml.etree.ElementTree as ElementTree                                                           # XML 응답 읽기
from pathlib import Path                                                                              # DDL 파일 위치

from common.query_log_config import load_project_environment                       # 저장소 루트 .env 읽기

API_URL = "https://apis.data.go.kr/1220000/retrieveCcctLworCd/getRetrieveCcctLworCd"                   # 공개 저장소 구현 예(CLNS-KR)의 주소. 문서에서 다시 확인 필요
KEY_NAMES = ("KCS_CONFIRM_ITEM_API_KEY", "DATA_GO_KR_SERVICE_KEY")                                      # 인증키 환경 변수 (앞의 것 먼저)
DAILY_LIMIT = 10000                                                                                   # 개발 계정 하루 트래픽
DEFAULT_MAX_CALLS = 9500                                                                              # 하루 상한 전에 멈출 호출 수(다른 시험 호출 여유)
RETRY_WAITS = (5, 15, 30, 60)                                                                         # 연결이 끊기면 이 초만큼 쉬고 다시 (네 번)
STOP_AFTER_FAILS = 5                                                                                  # 재시도까지 실패한 번호가 연달아 이만큼이면 멈춤
SENT = {"requests": 0}                                                                                # 재시도까지 센 실제 요청 수 (하루 상한 계산)
CALL_GAP = 0.1                                                                                        # 호출 사이 쉬는 초(초당 상한 대비)
ROOT = Path(__file__).resolve().parents[4]                                                            # 저장소 루트
OUT_DIR = ROOT / "research" / "trade_compliance_assistant" / "data" / "raw" / "open" / "kr_customs_confirm"  # 원천 자료 보관 관례(raw/open)
SOURCE_URL = "https://www.data.go.kr/data/15101589/openapi.do"
SAMPLE_LIMIT = 20                                                                                     # 요건이 있는 응답 원문을 samples/ 에 남길 수
CHECK_FIELDS = ["hs_cd", "imex_tp_cd", "item_cnt", "result_cd", "result_msg", "checked_at"]
OK_CODES = {"00", "0", "000", "INFO-000", "NORMAL", "NORMAL SERVICE."}                                  # 정상 결과 코드 후보
FIELD_NAMES = {                                                                                       # 열 → 응답 항목 이름 후보 (앞의 것 먼저, 대소문자 무시)
    "hs": ("hsSgn", "hsCd", "hsSgnCd"),
    "law_cd": ("dcerCfrmLworCd", "cfrmLworCd", "lworCd"),
    "law_nm": ("dcerCfrmLworNm", "cfrmLworNm", "lworNm"),
    "agency_cd": ("reqApreIttCd", "apreIttCd", "reqAprvIttCd"),
    "agency_nm": ("reqApreIttNm", "apreIttNm", "reqAprvIttNm"),
    "start": ("aplyStrtDt", "aplyBgnDt", "aplyStrtDd"),
}
FIELD_SUFFIXES = {"law_cd": "lworcd", "law_nm": "lwornm", "agency_cd": "ittcd", "agency_nm": "ittnm", "start": "strtdt"}  # 후보에 없으면 끝말로 찾음

HS_SQL = """
SELECT DISTINCT NATIONAL_CD_RAW AS HS_CD
  FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY
 WHERE (IMPORT_CUSTOMS_TERRITORY_ID = :territory
        OR IMPORT_CUSTOMS_TERRITORY_ID IN (SELECT TERRITORY_ID FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY WHERE TERRITORY_CD = :territory))
   AND REGEXP_LIKE(NATIONAL_CD_RAW, '^[0-9]{10}$')
 ORDER BY HS_CD
"""


# ==============================================================
# 실행 기록 한 줄(JSON). 인증키는 넣지 않는다
# ==============================================================
def log(**record) -> None:
    print(json.dumps(record, ensure_ascii=False, default=str), flush=True)


def service_key() -> str:
    load_project_environment()                                                                        # 저장소 루트 .env (이미 있는 환경 변수는 그대로)
    for name in KEY_NAMES:
        if (value := (os.getenv(name) or "").strip()):
            return urllib.parse.unquote(value)                                                        # 포털의 Encoding 키·Decoding 키 어느 쪽을 넣어도 같은 값
    raise KeyError("저장소 루트 .env 에 KCS_CONFIRM_ITEM_API_KEY=<인증키> 를 넣어 주세요.")


def masked(text: str) -> str:
    return re.sub(r"(serviceKey=)[^&\s]+", r"\1***", text)                                            # 오류 문장에 주소가 섞여도 키는 가림


# ==============================================================
# API 한 번 부르기: (결과 코드, 결과 메시지, 전체 건수, 요건 행 목록)
# ==============================================================
def call(key: str, params: dict) -> tuple[str, str, int | None, list[dict], str]:
    url = API_URL + "?" + urllib.parse.urlencode({"serviceKey": key, **params})
    request = urllib.request.Request(url, headers={"User-Agent": "trade-compliance-assistant-collector"})

    for attempt in range(len(RETRY_WAITS) + 1):                                                       # 일시 오류·연결 끊김은 쉬었다가 다시
        SENT["requests"] += 1
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body: bytes = response.read()
                text: str = body.decode("utf-8", errors="replace").replace(key, "***")                # 응답에 키가 섞여 와도 남기지 않음
                return (*parse(body), text)
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == len(RETRY_WAITS):
                raise RuntimeError(masked(f"HTTP {error.code}: {error.reason}")) from None
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, OSError) as error:
            reason = masked(f"{type(error).__name__}: {getattr(error, 'reason', error)}")
            if attempt == len(RETRY_WAITS):
                raise RuntimeError(f"접속 실패: {reason}") from None
        log(step="retry", attempt=attempt + 1, wait=RETRY_WAITS[attempt], reason=reason)
        time.sleep(RETRY_WAITS[attempt])
    raise RuntimeError("API 호출 실패")


def leaf_values(element: ElementTree.Element) -> dict[str, str]:
    return {child.tag: (child.text or "").strip() for child in element if len(child) == 0}


def parse(body: bytes) -> tuple[str, str, int | None, list[dict]]:
    root = ElementTree.fromstring(body)
    tags = {element.tag.lower(): (element.text or "").strip() for element in root.iter() if len(element) == 0}
    code = next((tags[name] for name in ("resultcode", "returnreasoncode", "ntcecd", "rtnCd".lower()) if tags.get(name)), "")
    message = next((tags[name] for name in ("resultmsg", "returnauthmsg", "errmsg", "ntcectn") if tags.get(name)), "")
    total = next((int(tags[name]) for name in ("totalcount", "tcnt", "totcnt") if (tags.get(name) or "").isdigit()), None)
    rows = [leaf_values(element) for element in root.iter()
            if len(element) >= 3 and all(len(child) == 0 for child in element)
            and any(child.tag.lower() in {name.lower() for names in FIELD_NAMES.values() for name in names}
                    or child.tag.lower().endswith(tuple(FIELD_SUFFIXES.values())) for child in element)]   # 요건 항목이 든 묶음만
    return code, message, total, rows


def field(row: dict, name: str) -> str:
    lowered = {tag.lower(): value for tag, value in row.items()}
    for candidate in FIELD_NAMES[name]:
        if lowered.get(candidate.lower()):
            return lowered[candidate.lower()]
    suffix = FIELD_SUFFIXES.get(name)
    return next((value for tag, value in lowered.items() if suffix and tag.endswith(suffix) and value), "")


def is_ok(code: str) -> bool:
    return code.strip().upper() in OK_CODES or code.strip() == ""                                    # 결과 코드가 없는 응답은 정상으로 본다


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except OSError:
        return ""


# ==============================================================
# 수집 결과를 받는 곳(파일). done() 은 다시 부르지 않을 번호, save() 는 번호 하나의 결과. DB 적재는 load_customs_confirm
# ==============================================================
class FileSink:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "samples").mkdir(exist_ok=True)
        self.items, self.checks, self.samples = folder / "items.jsonl", folder / "checks.csv", folder / "samples"

    def done(self, imex: str) -> set[str]:
        if not self.checks.is_file():
            return set()
        with self.checks.open(encoding="utf-8-sig", newline="") as handle:
            return {row["hs_cd"] for row in csv.DictReader(handle) if row["imex_tp_cd"] == imex and row["result_cd"] == "OK"}

    def save(self, hs: str, imex: str, code: str, message: str, rows: list[dict], body: str) -> None:
        stamp: str = now()
        with self.items.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps({"hs_cd": hs, "imex_tp_cd": imex, "collected_at": stamp, "item": row}, ensure_ascii=False) + "\n")
        new: bool = not self.checks.is_file()
        with self.checks.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as handle:   # 처음 만들 때만 BOM(엑셀에서 한글이 깨지지 않게)
            writer = csv.DictWriter(handle, fieldnames=CHECK_FIELDS)
            if new:
                writer.writeheader()
            writer.writerow({"hs_cd": hs, "imex_tp_cd": imex, "item_cnt": len(rows), "result_cd": "OK" if is_ok(code) else code[:20] or "ERROR",
                             "result_msg": message[:200], "checked_at": stamp})
        if rows and body and len(list(self.samples.glob("*.xml"))) < SAMPLE_LIMIT:                    # 요건이 있는 응답 원문 몇 개(모양 확인용)
            (self.samples / f"{hs}_{imex}.xml").write_text(body, encoding="utf-8")

    def manifest(self, run: dict) -> None:
        path: Path = self.folder / "manifest.json"
        data: dict = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"runs": []}
        rows: list[dict] = []
        if self.checks.is_file():
            with self.checks.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        latest: dict[str, dict] = {row["hs_cd"] + row["imex_tp_cd"]: row for row in rows}             # 같은 번호를 다시 조회했으면 마지막 기록
        data |= {"source": SOURCE_URL, "license": "이용허락범위 제한 없음 (공공데이터포털 표시)", "api_url": API_URL,
                 "note": "인증키는 담지 않음. items.jsonl 한 줄 = 요건 한 행(item 은 응답 항목 원문), checks.csv 한 줄 = 번호 하나의 조회 기록(0건 포함)",
                 "checked_hs": len(latest), "hs_with_items": sum(1 for row in latest.values() if row["item_cnt"] not in ("0", "")),
                 "item_rows": sum(int(row["item_cnt"] or 0) for row in latest.values()),
                 "not_ok": sum(1 for row in latest.values() if row["result_cd"] != "OK"), "updated_at": now()}
        data["runs"].append(run)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.items_csv()

    def items_csv(self) -> None:
        """검토용 items.csv: items.jsonl 을 펼친 표. 열 이름은 응답 항목 이름 그대로 (테이블 설계 전이라 바꾸지 않음)."""
        if not self.items.is_file():
            return
        records = [json.loads(line) for line in self.items.read_text(encoding="utf-8").splitlines() if line.strip()]
        tags: list[str] = sorted({tag for record in records for tag in record["item"]})
        with (self.folder / "items.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["hs_cd", "imex_tp_cd", "collected_at", *tags])
            for record in records:
                writer.writerow([record["hs_cd"], record["imex_tp_cd"], record["collected_at"], *(record["item"].get(tag, "") for tag in tags)])


def hs_codes(territory: str, hs_file: str | None) -> list[str]:
    if hs_file:                                                                                       # 번호 목록 파일(한 줄에 하나)이 있으면 DB 를 읽지 않음
        codes = [re.sub(r"\D", "", line) for line in Path(hs_file).read_text(encoding="utf-8").splitlines()]
        return sorted({code for code in codes if len(code) == 10})
    from .oracle_connection import connect as connect_oracle
    with connect_oracle() as connection, connection.cursor() as cursor:                               # 읽기만 (KOR 관세율표의 10자리)
        return [row[0] for row in cursor.execute(HS_SQL, territory=territory)]


def collect(sink, key: str, imex: str, max_calls: int, codes: list[str]) -> None:
    done: set[str] = sink.done(imex)
    todo = [code for code in codes if code not in done]
    log(step="plan", hs_total=len(codes), already_checked=len(done), to_call=min(len(todo), max_calls), left_after_today=max(0, len(todo) - max_calls))
    calls = items = errors = 0
    stop: str = ""
    started: str = now()

    fails = 0                                                                                         # 재시도까지 실패한 번호가 연달아 몇 개인지
    first_sent: int = SENT["requests"]
    try:
        for hs in todo[:max_calls]:
            if SENT["requests"] - first_sent >= max_calls:                                            # 재시도 요청도 하루 상한에 셈
                stop = f"이번 실행 요청 수 상한 {max_calls}"
                break
            try:
                code, message, _total, rows, body = call(key, {"hsSgn": hs, "imexTpcd": imex, "numOfRows": 100, "pageNo": 1})
            except RuntimeError as error:
                errors += 1
                fails += 1
                sink.save(hs, imex, "ERROR", str(error), [], "")                                      # 정상이 아닌 기록으로 남기고 다음 번호로 (다음 실행에 다시 부름)
                log(step="error", hs=hs, error=str(error))
                if fails >= STOP_AFTER_FAILS:
                    stop = f"연결 실패가 {fails}번 이어져 멈춤. 잠시 뒤 같은 명령으로 이어서 받으세요"
                    break
                continue
            fails = 0
            calls += 1
            if not is_ok(code) and code in ("22", "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"):  # 하루 상한
                stop = f"하루 호출 상한 ({code} {message})"
                break
            sink.save(hs, imex, code, message, rows, body)
            items += len(rows)
            if calls % 200 == 0:
                log(step="progress", calls=calls, items=items, errors=errors, requests=SENT["requests"] - first_sent)
            time.sleep(CALL_GAP)
    except KeyboardInterrupt:                                                                         # Ctrl+C 로 멈춰도 manifest·items.csv 는 남김
        stop = "사용자가 멈춤"
    finally:
        left: int = len([code for code in todo if code not in sink.done(imex)])
        run = {"started_at": started, "ended_at": now(), "calls": calls, "requests": SENT["requests"] - first_sent, "items": items,
               "errors": errors, "imex": imex, "stop": stop, "left": left, "commit": git_commit()}
        sink.manifest(run)
        log(step="stop" if stop else "done", reason=stop, calls=calls, requests=run["requests"], items=items, errors=errors,
            left=left, daily_limit=DAILY_LIMIT)


def collect_list(sink, key: str, imex: str, max_calls: int, rows_per_page: int) -> None:
    page, calls, saved = 1, 0, 0
    grouped: dict[str, list[dict]] = {}
    while calls < max_calls:
        code, message, total, rows, _body = call(key, {"imexTpcd": imex, "numOfRows": rows_per_page, "pageNo": page})
        calls += 1
        if not is_ok(code):
            log(step="stop", code=code, message=message, page=page, calls=calls)
            break
        for row in rows:
            grouped.setdefault(re.sub(r"\D", "", field(row, "hs"))[:10], []).append(row)
        log(step="page", page=page, rows=len(rows), total=total, calls=calls)
        if not rows or (total is not None and page * rows_per_page >= total):
            break
        page += 1
        time.sleep(CALL_GAP)
    for hs, rows in grouped.items():
        if len(hs) == 10:
            sink.save(hs, imex, "00", "", rows, "")
            saved += len(rows)
    sink.manifest({"started_at": now(), "calls": calls, "hs": len(grouped), "items": saved, "imex": imex, "mode": "list", "commit": git_commit()})
    log(step="done", calls=calls, hs=len(grouped), items=saved)


def collect_prefix(sink, key: str, imex: str, max_calls: int, codes: list[str], length: int, rows_per_page: int) -> None:
    """앞자리(2·4·6자리)로 한 번에 여러 번호를 받는다 (--probe 로 앞자리 조회가 된다고 확인된 경우만). 받은 행은 번호마다 나눠 남긴다."""
    done: set[str] = sink.done(imex)
    groups: dict[str, list[str]] = {}
    for code in codes:
        groups.setdefault(code[:length], []).append(code)
    todo = {prefix: members for prefix, members in groups.items() if any(code not in done for code in members)}
    log(step="plan", mode=f"prefix{length}", hs_total=len(codes), prefixes=len(groups), prefixes_left=len(todo))
    calls = items = errors = 0
    stop: str = ""
    started: str = now()
    for prefix, members in todo.items():
        rows_by_hs: dict[str, list[dict]] = {}
        page, complete, code, message = 1, False, "", ""
        while calls < max_calls:
            try:
                code, message, total, rows, _body = call(key, {"hsSgn": prefix, "imexTpcd": imex, "numOfRows": rows_per_page, "pageNo": page})
            except RuntimeError as error:
                errors += 1
                log(step="error", prefix=prefix, page=page, error=str(error))
                break
            calls += 1
            if not is_ok(code):
                if code in ("22", "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"):
                    stop = f"하루 호출 상한 ({code} {message})"
                break
            for row in rows:
                rows_by_hs.setdefault(re.sub(r"\D", "", field(row, "hs"))[:10], []).append(row)
            if not rows or total is None or page * rows_per_page >= total:
                complete = True
                break
            page += 1
            time.sleep(CALL_GAP)
        if complete:                                                                                  # 끝까지 받은 앞자리만 남김 (중간에 끊기면 다음에 다시)
            for hs in members:
                sink.save(hs, imex, code, message, rows_by_hs.pop(hs, []), "")
            for hs, rows in rows_by_hs.items():                                                       # 관세율표 목록에 없는 번호도 버리지 않음
                if len(hs) == 10:
                    sink.save(hs, imex, code, message, rows, "")
            items += sum(len(rows) for rows in rows_by_hs.values())
        if stop or calls >= max_calls or errors >= 20:
            stop = stop or ("오류 20번" if errors >= 20 else "이번 실행 호출 수 상한")
            break
    run = {"started_at": started, "ended_at": now(), "mode": f"prefix{length}", "calls": calls, "errors": errors, "imex": imex,
           "stop": stop, "commit": git_commit()}
    sink.manifest(run)
    log(step="stop" if stop else "done", reason=stop, calls=calls, errors=errors)


def main() -> None:
    parser = argparse.ArgumentParser(description="세관장확인대상물품(수입·수출 요건) 수집")
    parser.add_argument("--probe", metavar="HS10", help="API 1번 불러 응답 항목을 보여 줌 (DB 안 건드림)")
    parser.add_argument("--probe-list", action="store_true", help="HS 없이 목록을 주는지 API 1번으로 확인")
    parser.add_argument("--plan", action="store_true", help="호출 수 계획만 (API 호출 없음)")
    parser.add_argument("--probe-rows", type=int, default=100, help="--probe·--probe-list 한 번에 달라고 할 행 수 (기본 100)")
    parser.add_argument("--page", type=int, default=1, help="--probe·--probe-list 페이지 번호 (기본 1)")
    parser.add_argument("--prefix-len", type=int, choices=(2, 4, 6), help="앞자리로 한 번에 받기 (--probe 로 앞자리 조회가 된다고 확인된 경우만)")
    parser.add_argument("--list", action="store_true", help="HS 없이 페이지 단위로 받기 (--probe-list 로 확인된 경우만)")
    parser.add_argument("--rows", type=int, default=1000, help="--list 한 페이지 행 수 (기본 1000, 포털 상한은 확인 필요)")
    parser.add_argument("--imex", default="2", help="수출입 구분 코드 (기본 2 = 수입으로 가정, --probe 로 확인)")
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS, help=f"이번 실행의 최대 호출 수 (기본 {DEFAULT_MAX_CALLS})")
    parser.add_argument("--territory", default="KOR", help="HS 10자리를 가져올 관세율 영역 (기본 KOR)")
    parser.add_argument("--to-files", action="store_true", help="파일로만 남김 (기본 동작과 같음)")
    parser.add_argument("--out", default=str(OUT_DIR), help="저장 폴더 (기본 research/trade_compliance_assistant/data/raw/open/kr_customs_confirm)")
    parser.add_argument("--hs-file", help="조회할 HS 10자리 목록 파일(한 줄에 하나). 없으면 Oracle 관세율표에서 읽기만 함")
    args = parser.parse_args()

    if args.probe or args.probe_list:
        params = {"imexTpcd": args.imex, "numOfRows": args.probe_rows, "pageNo": args.page}
        params |= {"hsSgn": re.sub(r"\D", "", args.probe)} if args.probe else {}
        code, message, total, rows, body = call(service_key(), params)
        record = {"step": "probe", "at": now(), "params": params, "result_code": code, "message": message, "total": total,
                  "rows": len(rows), "distinct_hs": len({field(row, "hs") for row in rows}), "tags": sorted({tag for row in rows for tag in row}), "sample": rows[:3],
                  "mapped": [{name: field(row, name) for name in FIELD_NAMES} for row in rows[:3]]}
        folder = Path(args.out) / "probe"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{args.probe or 'list'}"
        (folder / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / f"{name}.xml").write_text(body, encoding="utf-8")                                   # 응답 원문(키 없음)
        log(**record | {"saved": str(folder / name)})
        return

    sink = FileSink(Path(args.out))                                                                   # 기본: 파일로만
    if args.plan:
        codes = hs_codes(args.territory, args.hs_file)
        done = sink.done(args.imex)
        left = len([code for code in codes if code not in done])
        log(step="plan", hs_total=len(codes), already_checked=len(done), to_call_today=min(left, args.max_calls),
            days_at_limit=-(-left // args.max_calls), out=str(sink.folder), note="--plan 을 빼면 API 를 불러 파일로 남깁니다")
        return
    if args.list:
        collect_list(sink, service_key(), args.imex, args.max_calls, args.rows)
    elif args.prefix_len:
        collect_prefix(sink, service_key(), args.imex, args.max_calls, hs_codes(args.territory, args.hs_file), args.prefix_len, args.rows)
    else:
        collect(sink, service_key(), args.imex, args.max_calls, hs_codes(args.territory, args.hs_file))


if __name__ == "__main__":
    main()
