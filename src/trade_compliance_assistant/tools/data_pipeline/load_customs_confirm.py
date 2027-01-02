"""세관장 확인 요건 수집 파일(items.jsonl·checks.csv)을 Oracle 네 테이블에 넣습니다 (2차, 키 승계 구조).

대상: TCA_CSTM_CFRM(요건 기준), TCA_CSTM_CFRM_LINK(HS 번호-요건 연결), TCA_CSTM_CFRM_CHK(번호별 조회 기록),
      TCA_CSTM_CFRM_EVD(연결 근거: 응답 한 줄). 원천 파일 items.jsonl 은 TCA_SOURCE_ARTIFACT 에 한 행으로 등록한다.
SQL: 151(검증)·152(되돌리기)·153(출처·이용 조건·공통코드)은 database/oracle/trade_compliance_assistant/.
     150(만들기)·154(1차 구조 지우기)는 DDL 이라 환경 변수 TCA_DDL_DIR 위치에서 읽는다
수집 파일: research/trade_compliance_assistant/data/raw/open/kr_customs_confirm (collect_customs_confirm 이 만든다)

실행 위치: 프로젝트 루트 (사용자 PC). 모듈 이름 앞부분은 아래에서 ... 로 줄였다
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_customs_confirm
      -> 계획만 (DB 는 읽기만): 판본·HS 확인, 넣을 기준·연결·조회 기록·근거 수, 새로 생길 줄, 공통코드에 없는 코드
  ... load_customs_confirm --drop-old            -> 1차 구조(옛 TCA_CSTM_CFRM·TCA_CSTM_CFRM_CHK·SEQ 2개) 중 남은 것만 보여 줌
  ... load_customs_confirm --drop-old --execute  -> 1차 표인지 칸으로 확인한 객체만 DROP (154 의 4개 문장 중 해당하는 것)
  ... load_customs_confirm --apply-ddl           -> 150 을 문장마다 실행 (다섯 객체가 이미 2차로 있으면 건너뜀)
  ... load_customs_confirm --apply-codes         -> 153 을 실행하고 COMMIT (있으면 건너뜀)
  ... load_customs_confirm --execute             -> 코드 추가, 기준·원천 파일 등록, 조회 기록·연결·근거 MERGE, 한 번에 COMMIT
  ... load_customs_confirm --verify              -> 151 검증 SQL 을 돌려 결과를 출력 (조회만)
  같은 명령을 다시 돌려도 중복이 생기지 않는다 (PK 로 MERGE, 같은 값이면 쓰지 않는다. 기준은 업무 키로 찾고 없을 때만 FN_GET_BIZ_ID 로 채번).

규칙
- 번호마다 checks.csv 의 마지막 기록만 쓰고, 그 기록이 정상(OK)인 번호만 넣는다. ERROR 로 남은 번호는 다음 수집 뒤에 들어간다.
- 요건 줄은 그 마지막 정상 조회 때 받은 줄만 쓴다. 근거 ROW_NO 는 items.jsonl 의 줄 번호(1부터), SHEET_NO 는 1.
- HS 판본은 --edition(기본 HSK2026)의 TCA_HS_EDITION 행이다. TCA_HS_CD 에 없는 10자리 번호는 넣지 않고 건수·예시를 알린다.
- PK 열(150)로 MERGE 하고 값이 다른 행만 갱신한다. 물리 FK 는 없어 부모 키는 이 도구가 맞춘다. 원천에서 빠진 옛 연결은 지우지 않고(데이터 보존) 건수만 알린다.
- 쓰는 다른 테이블: TCA_CMN_CD(CFRM_LAW·CFRM_AGNC 코드 추가), TCA_SOURCE_ARTIFACT(items.jsonl 한 행). Neo4j 는 건드리지 않는다.
- 비밀번호·접속 정보·API 키는 출력하지 않는다.
"""

import argparse                                                                                       # 실행 모드 인자
import csv                                                                                            # 조회 기록 파일
import hashlib                                                                                        # 원천 파일 내용 해시
import json                                                                                           # 요건 줄 파일·로그 출력
import re                                                                                             # 날짜 숫자만 남기기
from pathlib import Path                                                                              # 수집 폴더

from .ddl_dir import ddl_file                                                                         # 환경 변수로 지정한 DDL 위치

ROOT = Path(__file__).resolve().parents[4]                                                            # 저장소 루트
OUT_DIR = ROOT / "research" / "trade_compliance_assistant" / "data" / "raw" / "open" / "kr_customs_confirm"
SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"
SOURCE_KEY = "SRC_KR_CUSTOMS_CONFIRM"                                                                 # TCA_DATA_SOURCE.SOURCE_KEY (153 이 등록)
USER_ID = "TCA_CSTM_CFRM_V1"                                                                          # 등록자·수정자 ID
BATCH = 1000                                                                                          # executemany 묶음 크기
LAW_GROUP, AGENCY_GROUP = "CFRM_LAW", "CFRM_AGNC"                                                     # 이 도구가 코드를 더하는 공통코드 그룹
NEEDED_GROUPS = ("IMEX", "CFRM_LAW", "CFRM_AGNC", "CFRM_SRC_KIND")
ARTIFACT_SLOT = "kr_customs_confirm_items"                                                            # TCA_SOURCE_ARTIFACT.ARTIFACT_SLOT
API_URL = "https://apis.data.go.kr/1220000/retrieveCcctLworCd/getRetrieveCcctLworCd"                  # 수집기와 같은 호출 주소 (키 없음)
REQUEST_CONTEXT = "imexTpcd=2(수입), hsSgn=HS 10자리 번호 하나씩. 서비스 키는 기록하지 않음"
SHEET_NO = 1                                                                                          # jsonl 은 시트가 없어 1
TIMESTAMP_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SSTZH:TZM'                                                   # 수집 시각 문자열(ISO, 시간대 포함)
SQL_DIR = ROOT / "database" / "oracle" / "trade_compliance_assistant"
SQL_FILES = {"ddl": "150_proposed_customs_confirm_create.sql", "verify": "151_proposed_customs_confirm_verify.sql",
             "codes": "153_proposed_customs_confirm_codes.sql", "drop_old": "154_proposed_customs_confirm_v1_drop.sql"}
DDL_KINDS = ("ddl", "drop_old")                                                                       # TCA_DDL_DIR 에서 읽는 종류
NEW_OBJECTS = ("TCA_CSTM_CFRM", "TCA_CSTM_CFRM_LINK", "TCA_CSTM_CFRM_CHK", "TCA_CSTM_CFRM_EVD", "SEQ_TCA_CSTM_CFRM")
RAW_KEYS = ("hs_raw", "start_raw", "law_cd_raw", "law_nm_raw", "agency_cd_raw", "agency_nm_raw", "doc_raw", "src_kind_raw")
ALLOWED = {                                                                                           # 파일마다 실행을 허용하는 문장 시작 (그 밖의 문장이 있으면 멈춤)
    "ddl": (f"CREATE SEQUENCE {SCHEMA}.SEQ_TCA_CSTM_CFRM ", f"CREATE TABLE {SCHEMA}.TCA_CSTM_CFRM",
            f"CREATE INDEX {SCHEMA}.IDX_TCA_CSTM_CFRM", f"ALTER TABLE {SCHEMA}.TCA_CSTM_CFRM",
            f"COMMENT ON TABLE {SCHEMA}.TCA_CSTM_CFRM",
            f"COMMENT ON COLUMN {SCHEMA}.TCA_CSTM_CFRM"),
    "codes": (f"INSERT INTO {SCHEMA}.TCA_DATA_SOURCE ", f"INSERT INTO {SCHEMA}.TCA_SOURCE_TERMS ",
              f"INSERT INTO {SCHEMA}.TCA_CMN_CD_GRP ", f"INSERT INTO {SCHEMA}.TCA_CMN_CD "),
    "verify": ("SELECT",),
    "drop_old": (f"DROP TABLE {SCHEMA}.TCA_CSTM_CFRM PURGE", f"DROP TABLE {SCHEMA}.TCA_CSTM_CFRM_CHK PURGE",
                 f"DROP SEQUENCE {SCHEMA}.SEQ_TCA_CSTM_CFRM", f"DROP SEQUENCE {SCHEMA}.SEQ_TCA_CSTM_CFRM_CHK"),
}

TERRITORY_SQL = f"""
SELECT TERRITORY_KIND_CD, TERRITORY_ID FROM {SCHEMA}.TCA_TERRITORY
 WHERE TERRITORY_CD = :territory OR TERRITORY_ID = :territory
"""
EDITION_SQL = f"""
SELECT HS_EDITION_ID, EDITION_LABEL, VALID_START_DATE, VALID_END_DATE FROM {SCHEMA}.TCA_HS_EDITION
 WHERE TERRITORY_KIND_CD = :kind AND TERRITORY_ID = :territory AND SCHEME_CD = 'KOREAN_HSK' AND EDITION_KEY = :edition_key
"""
HS10_SQL = f"""
SELECT HS_CD FROM {SCHEMA}.TCA_HS_CD
 WHERE TERRITORY_KIND_CD = :kind AND TERRITORY_ID = :territory AND HS_EDITION_ID = :edition AND LENGTH(HS_CD) = 10
"""
SOURCE_SQL = f"""
SELECT S.DATA_SOURCE_ID, (SELECT COUNT(*) FROM {SCHEMA}.TCA_SOURCE_TERMS T WHERE T.DATA_SOURCE_ID = S.DATA_SOURCE_ID AND T.TERMS_NO = 1)
  FROM {SCHEMA}.TCA_DATA_SOURCE S WHERE S.SOURCE_KEY = :source_key
"""
GROUPS_SQL = f"SELECT CMN_CD_GRP_ID FROM {SCHEMA}.TCA_CMN_CD_GRP WHERE CMN_CD_GRP_ID IN ('IMEX', 'CFRM_LAW', 'CFRM_AGNC', 'CFRM_SRC_KIND')"
FILE_CODES_SQL = f"""
SELECT COUNT(*) FROM {SCHEMA}.TCA_CMN_CD
 WHERE (CMN_CD_GRP_ID = 'FILE_FORMAT' AND CMN_CD = 'JSONL') OR (CMN_CD_GRP_ID = 'COLLECTION_METHOD' AND CMN_CD = 'OPEN_API')
"""
CODES_SQL = f"SELECT CMN_CD_GRP_ID, CMN_CD, SORT_NO FROM {SCHEMA}.TCA_CMN_CD WHERE CMN_CD_GRP_ID IN ('CFRM_LAW', 'CFRM_AGNC')"
INSERT_CODE = f"""
INSERT INTO {SCHEMA}.TCA_CMN_CD (CMN_CD_GRP_ID, CMN_CD, CMN_CD_NM, SORT_NO, VALID_START_DATE, CREATE_USER_ID, UPDATE_USER_ID)
SELECT :grp, :cd, :nm, :sort_no, :start_date, :user_id, :user_id FROM DUAL
 WHERE NOT EXISTS (SELECT 1 FROM {SCHEMA}.TCA_CMN_CD C WHERE C.CMN_CD_GRP_ID = :grp AND C.CMN_CD = :cd)
"""
CFRM_SQL = f"SELECT CSTM_CFRM_ID, IMEX_CD, CFRM_LAW_CD, APRV_AGNC_CD, CFRM_DOC_NM FROM {SCHEMA}.TCA_CSTM_CFRM"
NEXT_ID_SQL = f"SELECT {SCHEMA}.FN_GET_BIZ_ID(:table_nm) FROM DUAL"
INSERT_CFRM = f"""
INSERT INTO {SCHEMA}.TCA_CSTM_CFRM (CSTM_CFRM_ID, DATA_SOURCE_ID, IMEX_CD, CFRM_LAW_CD, APRV_AGNC_CD, CFRM_DOC_NM, CREATE_USER_ID, UPDATE_USER_ID)
VALUES (:cfrm_id, :source_id, :imex_cd, :law_cd, :agency_cd, :doc_nm, :user_id, :user_id)
"""
LINK_KEYS_SQL = f"""
SELECT HS_CD, CSTM_CFRM_ID, VALID_START_DATE FROM {SCHEMA}.TCA_CSTM_CFRM_LINK
 WHERE TERRITORY_KIND_CD = :kind AND TERRITORY_ID = :territory AND HS_EDITION_ID = :edition
"""
CHK_KEYS_SQL = f"""
SELECT HS_CD, IMEX_CD FROM {SCHEMA}.TCA_CSTM_CFRM_CHK
 WHERE TERRITORY_KIND_CD = :kind AND TERRITORY_ID = :territory AND HS_EDITION_ID = :edition
"""
ARTIFACT_SQL = f"""
SELECT SOURCE_ARTIFACT_ID, CONTENT_HASH FROM {SCHEMA}.TCA_SOURCE_ARTIFACT
 WHERE DATA_SOURCE_ID = :source_id AND RELEASE_KEY = :release_key AND ARTIFACT_SLOT = :slot
"""
EVD_KEYS_SQL = f"SELECT HS_CD, CSTM_CFRM_ID, VALID_START_DATE, ROW_NO FROM {SCHEMA}.TCA_CSTM_CFRM_EVD WHERE SOURCE_ARTIFACT_ID = :artifact_id"
INSERT_ARTIFACT = f"""
INSERT INTO {SCHEMA}.TCA_SOURCE_ARTIFACT (SOURCE_ARTIFACT_ID, DATA_SOURCE_ID, TERMS_NO, ARTIFACT_SLOT, FILE_NM, FILE_FORMAT, ORIGINAL_URL,
       STORAGE_URI, CONTENT_HASH, BYTE_SIZE, COLLECTED_AT, CHARACTER_ENCODING, RELEASE_KEY, RELEASE_LABEL, COLLECTION_METHOD, REVIEW_STATE,
       REQUEST_CONTEXT, SOURCE_AS_OF, CREATE_USER_ID, UPDATE_USER_ID)
VALUES (:artifact_id, :source_id, 1, :slot, :file_nm, 'JSONL', :original_url, :storage_uri, :content_hash, :byte_size,
       TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'), 'UTF-8', :release_key, :release_label, 'OPEN_API', 'VERIFIED',
       :request_context, :source_as_of, :user_id, :user_id)
"""
UPDATE_ARTIFACT = f"""
UPDATE {SCHEMA}.TCA_SOURCE_ARTIFACT
   SET CONTENT_HASH = :content_hash, BYTE_SIZE = :byte_size, COLLECTED_AT = TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'),
       SOURCE_AS_OF = :source_as_of, UPDATE_DATE = SYSTIMESTAMP, UPDATE_USER_ID = :user_id
 WHERE SOURCE_ARTIFACT_ID = :artifact_id
   AND (CONTENT_HASH <> :content_hash OR BYTE_SIZE <> :byte_size OR DECODE(SOURCE_AS_OF, :source_as_of, 0, 1) = 1
        OR COLLECTED_AT <> TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'))
"""
HS_KEY_USING = ":kind TERRITORY_KIND_CD, :territory TERRITORY_ID, :edition HS_EDITION_ID, :hs_cd HS_CD"
HS_KEY_ON = ("T.TERRITORY_KIND_CD = S.TERRITORY_KIND_CD AND T.TERRITORY_ID = S.TERRITORY_ID AND T.HS_EDITION_ID = S.HS_EDITION_ID "
             "AND T.HS_CD = S.HS_CD")
MERGE_CHK = f"""
MERGE INTO {SCHEMA}.TCA_CSTM_CFRM_CHK T
USING (SELECT {HS_KEY_USING}, :imex_cd IMEX_CD FROM DUAL) S
   ON ({HS_KEY_ON} AND T.IMEX_CD = S.IMEX_CD)
WHEN MATCHED THEN UPDATE SET T.DATA_SOURCE_ID = :source_id, T.CFRM_ROW_CNT = :row_cnt, T.RESULT_CD = :result_cd,
     T.CHECKED_AT = TO_TIMESTAMP_TZ(:checked_at, '{TIMESTAMP_FORMAT}'), T.UPDATE_DATE = SYSTIMESTAMP, T.UPDATE_USER_ID = :user_id
     WHERE T.DATA_SOURCE_ID <> :source_id OR T.CFRM_ROW_CNT <> :row_cnt OR T.RESULT_CD <> :result_cd
        OR T.CHECKED_AT <> TO_TIMESTAMP_TZ(:checked_at, '{TIMESTAMP_FORMAT}')
WHEN NOT MATCHED THEN INSERT (TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, IMEX_CD, HS6_CD, DATA_SOURCE_ID, CFRM_ROW_CNT,
     RESULT_CD, CHECKED_AT, CREATE_USER_ID, UPDATE_USER_ID)
     VALUES (:kind, :territory, :edition, :hs_cd, :imex_cd, :hs6_cd, :source_id, :row_cnt, :result_cd,
     TO_TIMESTAMP_TZ(:checked_at, '{TIMESTAMP_FORMAT}'), :user_id, :user_id)
"""
MERGE_LINK = f"""
MERGE INTO {SCHEMA}.TCA_CSTM_CFRM_LINK T
USING (SELECT {HS_KEY_USING}, :cfrm_id CSTM_CFRM_ID, :start_date VALID_START_DATE FROM DUAL) S
   ON ({HS_KEY_ON} AND T.CSTM_CFRM_ID = S.CSTM_CFRM_ID AND T.VALID_START_DATE = S.VALID_START_DATE)
WHEN MATCHED THEN UPDATE SET T.COLLECTED_AT = TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'), T.UPDATE_DATE = SYSTIMESTAMP,
     T.UPDATE_USER_ID = :user_id
     WHERE T.COLLECTED_AT <> TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}')
WHEN NOT MATCHED THEN INSERT (TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE, HS6_CD, COLLECTED_AT,
     CREATE_USER_ID, UPDATE_USER_ID)
     VALUES (:kind, :territory, :edition, :hs_cd, :cfrm_id, :start_date, :hs6_cd, TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'),
     :user_id, :user_id)
"""
MERGE_EVD = f"""
MERGE INTO {SCHEMA}.TCA_CSTM_CFRM_EVD T
USING (SELECT {HS_KEY_USING}, :cfrm_id CSTM_CFRM_ID, :start_date VALID_START_DATE, :artifact_id SOURCE_ARTIFACT_ID,
              :sheet_no SHEET_NO, :row_no ROW_NO FROM DUAL) S
   ON ({HS_KEY_ON} AND T.CSTM_CFRM_ID = S.CSTM_CFRM_ID AND T.VALID_START_DATE = S.VALID_START_DATE
       AND T.SOURCE_ARTIFACT_ID = S.SOURCE_ARTIFACT_ID AND T.SHEET_NO = S.SHEET_NO AND T.ROW_NO = S.ROW_NO)
WHEN MATCHED THEN UPDATE SET T.HS_CD_RAW = :hs_raw, T.VALID_START_DATE_RAW = :start_raw, T.CFRM_LAW_CD_RAW = :law_cd_raw,
     T.CFRM_LAW_NM_RAW = :law_nm_raw, T.APRV_AGNC_CD_RAW = :agency_cd_raw, T.APRV_AGNC_NM_RAW = :agency_nm_raw,
     T.CFRM_DOC_NM_RAW = :doc_raw, T.SRC_KIND_CD_RAW = :src_kind_raw, T.COLLECTED_AT = TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'),
     T.UPDATE_DATE = SYSTIMESTAMP, T.UPDATE_USER_ID = :user_id
     WHERE DECODE(T.HS_CD_RAW, :hs_raw, 0, 1) = 1 OR DECODE(T.VALID_START_DATE_RAW, :start_raw, 0, 1) = 1 OR DECODE(T.CFRM_LAW_CD_RAW, :law_cd_raw, 0, 1) = 1
        OR DECODE(T.CFRM_LAW_NM_RAW, :law_nm_raw, 0, 1) = 1 OR DECODE(T.APRV_AGNC_CD_RAW, :agency_cd_raw, 0, 1) = 1 OR DECODE(T.APRV_AGNC_NM_RAW, :agency_nm_raw, 0, 1) = 1
        OR DECODE(T.CFRM_DOC_NM_RAW, :doc_raw, 0, 1) = 1 OR DECODE(T.SRC_KIND_CD_RAW, :src_kind_raw, 0, 1) = 1
        OR T.COLLECTED_AT <> TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}')
WHEN NOT MATCHED THEN INSERT (TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE, SOURCE_ARTIFACT_ID,
     SHEET_NO, ROW_NO, HS_CD_RAW, VALID_START_DATE_RAW, CFRM_LAW_CD_RAW, CFRM_LAW_NM_RAW, APRV_AGNC_CD_RAW, APRV_AGNC_NM_RAW,
     CFRM_DOC_NM_RAW, SRC_KIND_CD_RAW, COLLECTED_AT, CREATE_USER_ID, UPDATE_USER_ID)
     VALUES (:kind, :territory, :edition, :hs_cd, :cfrm_id, :start_date, :artifact_id, :sheet_no, :row_no, :hs_raw, :start_raw,
     :law_cd_raw, :law_nm_raw, :agency_cd_raw, :agency_nm_raw, :doc_raw, :src_kind_raw,
     TO_TIMESTAMP_TZ(:collected_at, '{TIMESTAMP_FORMAT}'), :user_id, :user_id)
"""
OBJECTS_SQL = f"""
SELECT OBJECT_NAME, OBJECT_TYPE FROM ALL_OBJECTS
 WHERE OWNER = '{SCHEMA}' AND OBJECT_NAME IN ('TCA_CSTM_CFRM', 'TCA_CSTM_CFRM_LINK', 'TCA_CSTM_CFRM_CHK', 'TCA_CSTM_CFRM_EVD',
                                                'SEQ_TCA_CSTM_CFRM', 'SEQ_TCA_CSTM_CFRM_CHK')
"""
COLUMNS_SQL = f"""
SELECT TABLE_NAME, COLUMN_NAME FROM ALL_TAB_COLUMNS
 WHERE OWNER = '{SCHEMA}' AND TABLE_NAME IN ('TCA_CSTM_CFRM', 'TCA_CSTM_CFRM_CHK') AND COLUMN_NAME IN ('HS_CD', 'CSTM_CFRM_CHK_ID')
"""


# ==============================================================
# 실행 기록 한 줄(JSON). 비밀번호·접속 정보·키는 넣지 않는다
# ==============================================================
def log(**record) -> None:
    print(json.dumps(record, ensure_ascii=False, default=str), flush=True)


# ==============================================================
# 수집 파일 읽기: 번호마다 마지막 조회 기록과 그때 받은 요건 줄(줄 번호 포함)
# 반환 (checks, items, skipped) checks = [{hs_cd, hs6_cd, imex_cd, row_cnt, result_cd, checked_at}], items = [item_row(...)]
# ==============================================================
def read_files(folder: Path) -> tuple[list[dict], list[dict], int]:
    with (folder / "checks.csv").open(encoding="utf-8-sig", newline="") as handle:
        latest: dict[tuple[str, str], dict] = {(row["hs_cd"], row["imex_tp_cd"]): row for row in csv.DictReader(handle)}  # 다시 조회했으면 마지막 기록
    ok = {key: row for key, row in latest.items() if row["result_cd"] == "OK"}
    skipped: int = len(latest) - len(ok)                                                              # ERROR 등으로 끝난 번호 (다음 수집 뒤에 넣음)
    items: list[dict] = []
    path: Path = folder / "items.jsonl"
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for row_no, line in enumerate(handle, 1):                                                 # 근거 ROW_NO = 파일 줄 번호
                if not line.strip():
                    continue
                record = json.loads(line)
                check = ok.get((record["hs_cd"], record["imex_tp_cd"]))
                if check and record["collected_at"] == check["checked_at"]:                           # 마지막 정상 조회 때 받은 줄만
                    items.append(item_row(record, row_no))
    checks = [{"hs_cd": hs, "hs6_cd": hs[:6], "imex_cd": imex, "row_cnt": int(row["item_cnt"] or 0), "result_cd": "OK",
               "checked_at": row["checked_at"]} for (hs, imex), row in sorted(ok.items())]
    return checks, items, skipped


# ==============================================================
# 응답 항목 하나 → 기준·연결·근거 바인드 값. 항목 이름은 2026-12-22 실제 응답으로 확인한 것
# *_raw 는 받은 그대로(근거 표), 나머지는 앞뒤 공백을 지운 값(기준·연결 표)
# ==============================================================
def item_row(record: dict, row_no: int) -> dict:
    item: dict = record["item"]
    fields = ("hsSgn", "aplyStrtDt", "dcerCfrmLworCd", "dcerCfrmLworNm", "reqApreIttCd", "reqApreIttNm", "reqCfrmIstmNm", "bfhnAffcRtmTpcd")
    raw = {name: item.get(field) for name, field in zip(RAW_KEYS, fields)}
    start: str = re.sub(r"\D", "", raw["start_raw"] or "")
    return {"hs_cd": record["hs_cd"], "hs6_cd": record["hs_cd"][:6], "imex_cd": record["imex_tp_cd"],
            "law_cd": (raw["law_cd_raw"] or "").strip(), "law_nm": (raw["law_nm_raw"] or "").strip(),
            "agency_cd": (raw["agency_cd_raw"] or "").strip(), "agency_nm": (raw["agency_nm_raw"] or "").strip(),
            "doc_nm": (raw["doc_raw"] or "").strip()[:200], "start_date": start if len(start) == 8 else "",
            "collected_at": record["collected_at"], "row_no": row_no, **raw}


def cfrm_key(row: dict) -> tuple:
    return (row["imex_cd"], row["law_cd"], row["agency_cd"], row["doc_nm"])                           # 기준 업무 키


def link_bk(row: dict) -> tuple:
    return (row["hs_cd"], cfrm_key(row), row["start_date"])                                           # 연결 논리 키를 기준 업무 키로 쓴 것 (영역·판본 고정)


# ==============================================================
# 값 검사: 비면 안 되는 칸이 빈 줄은 넣지 않고 알린다 (NOT NULL 칸)
# ==============================================================
def bad_rows(items: list[dict]) -> list[dict]:
    return [row for row in items if not (row["law_cd"] and row["agency_cd"] and row["doc_nm"] and row["start_date"])]


# ==============================================================
# 공통코드에 없는 법령·기관 코드 (코드, 이름, 처음 쓰인 적용 시작일)
# ==============================================================
def missing_codes(items: list[dict], existing: set[tuple[str, str]]) -> list[dict]:
    found: dict[tuple[str, str], dict] = {}
    for row in items:
        for group, code, name in ((LAW_GROUP, row["law_cd"], row["law_nm"]), (AGENCY_GROUP, row["agency_cd"], row["agency_nm"])):
            if (group, code) in existing:
                continue
            entry = found.setdefault((group, code), {"grp": group, "cd": code, "nm": name or code, "start_date": row["start_date"]})
            entry["start_date"] = min(entry["start_date"], row["start_date"])
    return [found[key] for key in sorted(found)]


# ==============================================================
# 원천 파일 행 값: 공개본 키는 수집을 시작한 날(YYYYMMDD). 이어받기 뒤에도 같은 행을 갱신한다
# ==============================================================
def artifact_values(folder: Path, items: list[dict]) -> dict:
    path: Path = folder / "items.jsonl"
    data: bytes = path.read_bytes() if path.is_file() else b""
    times: list[str] = sorted(row["collected_at"] for row in items) or ["1970-01-01T00:00:00+09:00"]
    release: str = times[0][:10].replace("-", "")
    try:
        storage = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:                                                                                # 저장소 밖 폴더(--out)면 그 경로 그대로
        storage = path.as_posix()
    return {"slot": ARTIFACT_SLOT, "file_nm": path.name, "original_url": API_URL, "storage_uri": storage,
            "content_hash": hashlib.sha256(data).hexdigest(), "byte_size": len(data), "collected_at": times[-1],
            "release_key": release, "release_label": f"{release[:4]}-{release[4:6]}-{release[6:]} 수집 시작분",
            "request_context": REQUEST_CONTEXT, "source_as_of": times[-1][:10].replace("-", "")}


# ==============================================================
# 바인드 묶음: 행 값 + 문장에 쓰인 공통 값(영역·판본·출처·사용자)만
# ==============================================================
def binds(statement: str, rows: list[dict], common: dict) -> list[dict]:
    used = {key: value for key, value in common.items() if f":{key}" in statement}
    return [row | used for row in rows]


def load(folder: Path, territory_code: str, edition_key: str, execute: bool) -> dict:
    from .oracle_connection import connect

    checks, items, skipped = read_files(folder)
    bad: list[dict] = bad_rows(items)
    items = [row for row in items if row not in bad]
    with connect() as connection, connection.cursor() as cursor:
        territory = cursor.execute(TERRITORY_SQL, territory=territory_code).fetchall()
        if len(territory) != 1:
            raise SystemExit(f"관세 영역을 하나로 찾지 못했습니다: {territory_code} ({len(territory)}건)")
        kind, territory_id = territory[0]
        editions = cursor.execute(EDITION_SQL, kind=kind, territory=territory_id, edition_key=edition_key).fetchall()
        if len(editions) != 1:
            raise SystemExit(f"HS 판본을 하나로 찾지 못했습니다: KOREAN_HSK {edition_key} ({len(editions)}건)")
        edition, edition_label, edition_start, edition_end = editions[0]
        source = cursor.execute(SOURCE_SQL, source_key=SOURCE_KEY).fetchall()
        groups = {row[0] for row in cursor.execute(GROUPS_SQL)}
        file_codes = cursor.execute(FILE_CODES_SQL).fetchone()[0]
        if not source or not source[0][1] or len(groups) < len(NEEDED_GROUPS) or file_codes < 2:
            raise SystemExit("153_proposed_customs_confirm_codes.sql(출처·이용 조건·공통코드)을 먼저 --apply-codes 로 실행하세요.")
        source_id: str = source[0][0]

        hs10 = {row[0] for row in cursor.execute(HS10_SQL, kind=kind, territory=territory_id, edition=edition)}
        missing_hs = sorted({row["hs_cd"] for row in checks} - hs10)
        checks = [row for row in checks if row["hs_cd"] in hs10]                                      # 품목 코드 표에 없는 번호는 넣지 않음
        items = [row for row in items if row["hs_cd"] in hs10]

        code_rows = cursor.execute(CODES_SQL).fetchall()
        next_sort: dict[str, int] = {}
        for group, _code, sort_no in code_rows:
            next_sort[group] = max(next_sort.get(group, 0), int(sort_no or 0))
        new_codes = missing_codes(items, {(row[0], row[1]) for row in code_rows})
        cfrm_ids: dict[tuple, str] = {tuple(row[1:]): row[0] for row in cursor.execute(CFRM_SQL)}
        id_keys: dict[str, tuple] = {value: key for key, value in cfrm_ids.items()}
        new_cfrm = sorted({cfrm_key(row) for row in items} - set(cfrm_ids))
        known_links = {(hs, id_keys.get(cid), start) for hs, cid, start in cursor.execute(LINK_KEYS_SQL, kind=kind, territory=territory_id,
                                                                                              edition=edition)}
        known_checks = {tuple(row) for row in cursor.execute(CHK_KEYS_SQL, kind=kind, territory=territory_id, edition=edition)}
        artifact = artifact_values(folder, items)
        found = cursor.execute(ARTIFACT_SQL, source_id=source_id, release_key=artifact["release_key"], slot=ARTIFACT_SLOT).fetchall()
        known_evd = ({(hs, id_keys.get(cid), start, row_no) for hs, cid, start, row_no in cursor.execute(EVD_KEYS_SQL, artifact_id=found[0][0])}
                     if found else set())

        file_links = {link_bk(row) for row in items}
        loaded_hs = {row["hs_cd"] for row in checks}
        plan = {"territory": territory_code, "territory_id": territory_id, "edition": edition_key, "edition_id": edition,
                "edition_label": edition_label, "edition_valid": f"{edition_start}~{edition_end}", "hs10_in_edition": len(hs10),
                "missing_hs": len(missing_hs), "checks": len(checks),
                "checks_new": len({(row["hs_cd"], row["imex_cd"]) for row in checks} - known_checks),
                "cfrm": len({cfrm_key(row) for row in items}), "cfrm_new": len(new_cfrm),
                "links": len(file_links), "links_new": len(file_links - known_links),
                "evd": len(items), "evd_new": sum(1 for row in items if link_bk(row) + (row["row_no"],) not in known_evd),
                "artifact": "갱신" if found else "새로 등록", "artifact_release_key": artifact["release_key"],
                "artifact_changed": bool(found) and found[0][1] != artifact["content_hash"],
                "skipped_not_ok": skipped, "bad_rows": len(bad), "new_codes": len(new_codes),
                "db_only_links": sum(1 for key in known_links if key[0] in loaded_hs and key not in file_links)}
        log(step="plan" if not execute else "execute", **plan, note="" if execute else "--execute 를 붙이면 넣습니다")
        if missing_hs:
            log(step="missing_hs", note="TCA_HS_CD 판본에 없어 넣지 않은 10자리 번호", sample=missing_hs[:10])
        if bad:
            log(step="bad_rows", sample=[{key: row[key] for key in ("hs_cd", "row_no", "law_cd", "agency_cd", "start_date")} for row in bad[:3]])
        if not execute:
            return plan

        common = {"kind": kind, "territory": territory_id, "edition": edition, "source_id": source_id, "user_id": USER_ID}
        for entry in new_codes:                                                                       # 공통코드에 없는 코드만 그룹 끝 순번으로 추가
            next_sort[entry["grp"]] = next_sort.get(entry["grp"], 0) + 10
            cursor.execute(INSERT_CODE, entry | {"sort_no": next_sort[entry["grp"]], "user_id": USER_ID})
        for key in new_cfrm:                                                                          # 기준: 업무 키가 없을 때만 채번
            cfrm_id: str = cursor.execute(NEXT_ID_SQL, table_nm="TCA_CSTM_CFRM").fetchone()[0]
            cursor.execute(INSERT_CFRM, dict(zip(("imex_cd", "law_cd", "agency_cd", "doc_nm"), key)) |
                           {"cfrm_id": cfrm_id, "source_id": source_id, "user_id": USER_ID})
            cfrm_ids[key] = cfrm_id
        if found:                                                                                     # 원천 파일: 같은 공개본이면 해시·크기·시각 갱신
            artifact_id: str = found[0][0]
            cursor.execute(UPDATE_ARTIFACT, {key: artifact[key] for key in ("content_hash", "byte_size", "collected_at", "source_as_of")} |
                           {"artifact_id": artifact_id, "user_id": USER_ID})
            artifact_written: int = cursor.rowcount
        else:
            artifact_id = cursor.execute(NEXT_ID_SQL, table_nm="TCA_SOURCE_ARTIFACT").fetchone()[0]
            cursor.execute(INSERT_ARTIFACT, artifact | {"artifact_id": artifact_id, "source_id": source_id, "user_id": USER_ID})
            artifact_written = 1

        link_rows: dict[tuple, dict] = {}
        evd_rows: list[dict] = []
        for row in items:
            link = {"hs_cd": row["hs_cd"], "cfrm_id": cfrm_ids[cfrm_key(row)], "start_date": row["start_date"],
                    "collected_at": row["collected_at"]}
            link_rows.setdefault(link_bk(row), link | {"hs6_cd": row["hs6_cd"]})
            evd_rows.append(link | {key: row[key] for key in (*RAW_KEYS, "row_no")} | {"artifact_id": artifact_id, "sheet_no": SHEET_NO})
        chk_rows = [{key: row[key] for key in ("hs_cd", "hs6_cd", "imex_cd", "row_cnt", "result_cd", "checked_at")} for row in checks]
        written: list[int] = []                                                                       # 조회 기록·연결·근거 순서로 실제 넣거나 고친 행 수
        for statement, rows in ((MERGE_CHK, chk_rows), (MERGE_LINK, list(link_rows.values())), (MERGE_EVD, evd_rows)):
            written.append(0)
            for start in range(0, len(rows), BATCH):
                cursor.executemany(statement, binds(statement, rows[start:start + BATCH], common))
                written[-1] += cursor.rowcount
        connection.commit()                                                                           # 코드·기준·원천 파일·조회 기록·연결·근거를 한 번에
        log(step="done", checks=len(chk_rows), cfrm_new=len(new_cfrm), links=len(link_rows), evd=len(evd_rows),
            artifact_id=artifact_id, new_codes=len(new_codes), checks_written=written[0], links_written=written[1], evd_written=written[2],
            artifact_written=artifact_written)
        return plan


# ==============================================================
# SQL 파일을 문장으로 나눈다: 주석 줄·SET 줄을 빼고 ; 로 끊는다 (문자열 안에 ; 가 없는 파일만 다룬다)
# ==============================================================
def statements(kind: str) -> list[str]:
    # ddl·drop_old 는 DDL 파일이라 저장소 밖에서 읽는다
    path = ddl_file(SQL_FILES[kind]) if kind in DDL_KINDS else SQL_DIR / SQL_FILES[kind]
    text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("--") and not line.upper().startswith("SET "))
    parts = [part.strip() for part in text.split(";") if part.strip()]
    for part in parts:
        if not part.upper().startswith(ALLOWED[kind]):
            raise SystemExit(f"{SQL_FILES[kind]} 에 허용하지 않은 문장이 있습니다: {part[:60]}")
    return parts


# ==============================================================
# 지금 DB 에 있는 세관장 확인 객체와 1차 표 표시 칸
# 반환 {"objects": {이름: 종류}, "old_main": 옛 TCA_CSTM_CFRM 인가, "old_chk": 옛 TCA_CSTM_CFRM_CHK 인가}
# ==============================================================
def object_state(cursor) -> dict:
    objects = {name: kind for name, kind in cursor.execute(OBJECTS_SQL)}
    columns = {(table, column) for table, column in cursor.execute(COLUMNS_SQL)}
    return {"objects": objects, "old_main": ("TCA_CSTM_CFRM", "HS_CD") in columns,
            "old_chk": ("TCA_CSTM_CFRM_CHK", "CSTM_CFRM_CHK_ID") in columns}


# ==============================================================
# 1차 구조 지우기 문장: 칸으로 1차 표임을 확인한 것만 고른다. 2차 표·다른 객체는 고르지 않는다
# 옛 TCA_CSTM_CFRM 이면 그 시퀀스 SEQ_TCA_CSTM_CFRM 도 1차 것이다 (2차 시퀀스는 2차 표와 함께 150 이 만든다)
# ==============================================================
def old_drops(state: dict) -> list[str]:
    wanted = set()
    if state["old_main"]:
        wanted.add(f"DROP TABLE {SCHEMA}.TCA_CSTM_CFRM PURGE")
        if "SEQ_TCA_CSTM_CFRM" in state["objects"]:
            wanted.add(f"DROP SEQUENCE {SCHEMA}.SEQ_TCA_CSTM_CFRM")
    if state["old_chk"]:
        wanted.add(f"DROP TABLE {SCHEMA}.TCA_CSTM_CFRM_CHK PURGE")
    if "SEQ_TCA_CSTM_CFRM_CHK" in state["objects"]:                                                   # 2차 구조에는 없는 시퀀스
        wanted.add(f"DROP SEQUENCE {SCHEMA}.SEQ_TCA_CSTM_CFRM_CHK")
    return [part for part in statements("drop_old") if part in wanted]                                # 154 의 문장·순서 그대로


def drop_old(execute: bool) -> None:
    from .oracle_connection import connect

    with connect() as connection, connection.cursor() as cursor:
        state = object_state(cursor)
        drops = old_drops(state)
        log(step="drop_old_plan", objects=state["objects"], old_main=state["old_main"], old_chk=state["old_chk"], drops=drops,
            note="" if execute else "--execute 를 붙이면 지웁니다")
        if not execute:
            return
        for part in drops:
            cursor.execute(part)
            log(step="drop_old", done=part)
        log(step="drop_old_done", dropped=len(drops), left=object_state(cursor)["objects"])


def run_sql(kind: str) -> None:
    from .oracle_connection import connect

    parts = statements(kind)
    with connect() as connection, connection.cursor() as cursor:
        if kind == "ddl":                                                                             # 다시 돌려도 안전하게: 다 있으면 건너뜀, 일부만 있으면 멈춤
            state = object_state(cursor)
            if old_drops(state):
                raise SystemExit("1차 구조가 남아 있습니다. --drop-old --execute 를 먼저 실행하세요.")
            present = [name for name in NEW_OBJECTS if name in state["objects"]]
            if len(present) == len(NEW_OBJECTS):
                log(step="ddl", skipped=True, note="2차 구조 다섯 객체가 이미 있습니다")
                return
            if present:
                raise SystemExit(f"2차 구조 일부만 있습니다: {present}. 멈춥니다.")
        for number, part in enumerate(parts, 1):
            cursor.execute(part)
            if kind == "verify":
                names = [column[0] for column in cursor.description]
                rows = [dict(zip(names, row)) for row in cursor.fetchmany(20)]
                log(step="verify", number=number, rows=len(rows), result=rows)
            elif kind == "codes":
                log(step="codes", number=number, inserted=cursor.rowcount)
        if kind == "codes":
            connection.commit()                                                                       # 153 은 다 넣은 뒤 한 번에
        log(step=kind, file=SQL_FILES[kind], statements=len(parts))


def main() -> None:
    parser = argparse.ArgumentParser(description="세관장 확인 요건 수집 파일을 Oracle 에 넣기")
    parser.add_argument("--execute", action="store_true", help="실제로 넣고 COMMIT (없으면 계획만). --drop-old 와 함께면 실제로 지움")
    parser.add_argument("--drop-old", action="store_true", help="1차 구조(옛 표 2개·시퀀스 2개) 지우기 계획 / --execute 와 함께 실행")
    parser.add_argument("--apply-ddl", action="store_true", help="150 실행: 시퀀스·테이블·인덱스·코멘트")
    parser.add_argument("--apply-codes", action="store_true", help="153 실행: 출처·이용 조건·공통코드, COMMIT")
    parser.add_argument("--verify", action="store_true", help="151 검증 SQL 실행 (조회만)")
    parser.add_argument("--out", default=str(OUT_DIR), help="수집 폴더 (기본 research/trade_compliance_assistant/data/raw/open/kr_customs_confirm)")
    parser.add_argument("--territory", default="KOR", help="관세 영역 코드 또는 ID (기본 KOR)")
    parser.add_argument("--edition", default="HSK2026", help="KOREAN_HSK 판본 키 (기본 HSK2026)")
    args = parser.parse_args()
    if args.drop_old:
        drop_old(args.execute)
        return
    for flag, kind in ((args.apply_ddl, "ddl"), (args.apply_codes, "codes"), (args.verify, "verify")):
        if flag:
            run_sql(kind)
            return
    load(Path(args.out), args.territory, args.edition, args.execute)


if __name__ == "__main__":
    main()
