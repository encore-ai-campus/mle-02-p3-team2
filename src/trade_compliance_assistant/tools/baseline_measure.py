"""무역 업무 프로젝트의 검색 단계 기준 성능을 최적화 전 상태로 측정하고 저장합니다. (읽기 전용, 유료 API 없음)

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.baseline_measure plan   --run-id RUN         # 문항·프록시 벡터·데이터 상태 고정
  ... reuse --run-id RUN --source-json <기준값 JSON>                                                                  # 고정한 문항·프록시 ID 를 그대로 재사용
  ... run   --run-id RUN --package simple_project --mode warm --reps 5                                              # 같은 프로세스에서 반복 측정
  ... run   --run-id RUN --package simple_project --mode cold                                                       # 새 프로세스의 첫 요청 포함 측정(여러 번 실행)
  ... merge --run-id RUN                                                                                            # 공개용 요약 JSON 생성

측정 범위
- 실제 질문 기반: 질문 원문을 검색어로 쓴 BM25 순위와 점수, 결정·규정 근거 선택, HS 후보 풀, 직접 관세율 조회, 관계 탐색.
- 저장 청크 임베딩 기반(프록시 벡터): 질문 임베딩 대신 질문 원문 BM25 1위 청크의 저장 임베딩을 질의 벡터로 쓴 벡터·RRF 시험.
  이 결과는 실제 사용자 질문의 검색 정확도가 아니라 최적화 전후의 같은 입력 비교용이다.
- 실제 질문 임베딩과 LLM 을 쓰는 종단 간 평가는 이 도구가 하지 않는다(미측정).

이 도구는 검색 소스를 수정하거나 대체하지 않고 각 패키지의 Repository·Corpus·rrf_fusion 을 그대로 호출합니다.
Repository.select 를 감싸 호출 횟수·시간·반환 건수·크기만 기록하며 DB 에 쓰지 않습니다. 원시 결과는 logs/ 에 저장합니다(Git 제외).
"""

import argparse                                                                                                                                         # 하위 명령과 실행 옵션
import ast                                                                                                                                              # 문자열로 저장된 문항 목록 해석
import hashlib                                                                                                                                          # 소스·문항 파일의 SHA256
import importlib                                                                                                                                        # 패키지 이름으로 모듈을 불러오기
import json                                                                                                                                             # 계획·결과 JSON 입출력
import platform                                                                                                                                         # 실행 환경 기록
import re                                                                                                                                               # 질문 속 연번·HS 번호 추출
import statistics                                                                                                                                       # 반복 측정의 중앙값
import subprocess                                                                                                                                       # Git 커밋·변경 상태 조회
import sys                                                                                                                                              # 경로 설정과 종료 코드
import time                                                                                                                                             # 단계별 실행 시간
from array import array                                                                                                                                 # Oracle VECTOR 바인드용 float 배열
from datetime import datetime                                                                                                                           # 실행 시각 기록
from pathlib import Path                                                                                                                                # 경로 처리

PACKAGE_ROOT = Path(__file__).resolve().parents[1]                                                                                                      # trade_compliance_assistant 폴더
PROJECT_ROOT = Path(__file__).resolve().parents[3]                                                                                                      # 저장소 루트
BASE_MODULE = "trade_compliance_assistant"                                                                                           # 패키지 import 접두어
QUESTION_FILES = {"QUESTION_SET": PACKAGE_ROOT / "docs" / "QUESTION_SET.json",
                  "QUESTION_SET_E1": PACKAGE_ROOT / "docs" / "QUESTION_SET_E1.json"}                                                                    # 기존 평가 질문 파일(수정하지 않음)
PACKAGES = {"simple": "oracle", "simple_project": "oracle", "simple_graph": "neo4j", "simple_project_graph": "neo4j"}                                   # 패키지별 실행 DB
AS_OF = "20261218"                                                                                                                                      # 고정 평가 기준일(QUESTION_SET_E1 의 기준일)
KINDS = ("CLASSIFICATION_DECISION", "CLASSIFICATION_RULE")
MATCH_TARGETS = {"A01": ["CPU", "냉각팬"], "A02": ["햇빛가리개", "뒤쪽 커버"], "A04": ["LED 시계", "무선충전기"], "B01": ["상의", "하의"],
                 "B04": ["캐러멜 팝콘", "초콜릿 팝콘"], "F01": ["인형", "인형 옷"], "E1-K-M01": ["상의", "하의"], "E1-K-M02": ["캐러멜 팝콘", "초콜릿 팝콘"],
                 "E1-K-X01": ["CPU", "냉각팬"], "E1-K-X02": ["햇빛가리개", "뒤쪽 커버"]}                                                                            # 비교 질문의 대상 물품(분석 LLM 의 compare_targets 대신 고정, 유료 API 없음)                                                                                              # 문서 종류별로 검색을 따로 수행
E1_SEARCH_GROUPS = ("K", "S", "X", "M", "G", "R", "C")                                                                                                  # 검색·조회를 하는 E1 그룹(U 미지원·D 가드레일·N 정보 부족은 제외)
CATEGORY_BY_TYPE = {                                                                                                                                    # QUESTION_SET 의 type 을 보고용 질문 유형으로 매핑
    "일상적인 세트상품 분류 (하나로 분류)": "세트",
    "구성품·상품별 개별 분류": "개별 품목",
    "판단이 어려운 질문": "복합물품",
    "전문 산업용 상품": "단품",
    "품목분류 판단 기준": "분류 기준",
    "국가별·협정별 관세율 비교": "직접 관세율",
    "HS 코드 직접 조회": "직접 관세율",
    "품목분류와 관세율 함께 확인 (2홉)": "분류와 관세율"}
CATEGORY_BY_GROUP = {"K": "직접 관세율", "S": "단품", "X": "복합물품", "M": "개별 품목", "G": "관계 탐색", "R": "분류 기준", "C": "분류와 관세율"}                                   # E1 그룹 매핑
TRAVERSAL_BY_SUFFIX = {"01": "reclassification", "02": "same_hs6", "03": "same_rule", "04": "hs_hierarchy"}                                             # E1-G 문항의 고정 Cypher
CALLS: list[dict] = []                                                                                                                                  # Repository.select 호출 기록(단계·이름·시간·행 수·바이트)
STAGE = {"name": "setup"}                                                                                                                               # 현재 측정 중인 단계 이름(호출 기록에 붙임)


# ==============================================================
# 파일 해시, Git 정보, 문자열 목록 해석 같은 작은 도구
# ==============================================================
def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()                                                                                                # 파일 내용 해시


def as_list(value: object) -> list:
    if isinstance(value, str):                                                                                                                          # 문항 파일에 문자열로 저장된 목록
        value = ast.literal_eval(value) if value.strip() else []                                                                                        # 문자열을 안전하게 목록으로 변환
    return list(value or [])                                                                                                                            # None 은 빈 목록


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True)                                                           # 읽기 전용 Git 명령 실행
    return result.stdout.strip()                                                                                                                        # 표준 출력만 사용


def json_size(rows: object) -> int:
    return len(json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8"))                                                                       # 반환 데이터 크기(바이트)


def median(values: list[float]) -> float:
    return round(statistics.median(values), 2) if values else 0.0                                                                                       # 반복 측정의 중앙값(ms)


# ==============================================================
# 평가 문항 선정: 지원 대상이고 검색·조회를 하는 문항을 두 질문 세트에서 그대로 고른다
# 선정 기준: QUESTION_SET 은 support_scope 가 SUPPORTED, QUESTION_SET_E1 은 그룹 K·S·X·M·G·R·C 이고 SUPPORTED
# ==============================================================
def select_questions() -> list[dict]:
    selected: list[dict] = []                                                                                                                           # 선정된 문항(원문 그대로 + 유형)
    base = json.loads(QUESTION_FILES["QUESTION_SET"].read_text(encoding="utf-8"))["questions"]                                                          # 기존 40문항
    e1 = json.loads(QUESTION_FILES["QUESTION_SET_E1"].read_text(encoding="utf-8"))["questions"]                                                         # 기존 E1 문항

    for item in base:                                                                                                                                   # 기본 문항 세트
        if item.get("support_scope") == "SUPPORTED":                                                                                                    # 지원 범위 문항만
            selected.append({"set": "QUESTION_SET", "id": item["id"], "category": CATEGORY_BY_TYPE.get(item["type"], "기타"),
                             "question": item["question"], "expected_entries": [int(n) for n in as_list(item.get("decision_entries"))],
                             "expected_codes": [str(c)[:6] for c in as_list(item.get("expected_codes"))], "countries": as_list(item.get("countries"))})

    for item in e1:                                                                                                                                     # E1 문항 세트
        group = item["group"].split()[0]                                                                                                                # 'K 한국 수입 ...' 에서 그룹 문자
        if group in E1_SEARCH_GROUPS and item.get("support_scope") == "SUPPORTED":                                                                      # 검색·조회를 하고 지원되는 문항만
            selected.append({"set": "QUESTION_SET_E1", "id": item["id"], "category": CATEGORY_BY_GROUP[group], "question": item["question"],
                             "expected_entries": [int(n) for n in as_list(item.get("decision_entries"))],
                             "expected_codes": [str(c)[:6] for c in as_list(item.get("expected_codes"))], "countries": as_list(item.get("countries"))})
    return selected


# ==============================================================
# 패키지 모듈과 Repository 를 준비하고 Repository.select 를 계측용으로 감싼다
# 감싼 함수는 원래 select 를 그대로 호출하고 시간·행 수·크기만 CALLS 에 남긴다
# ==============================================================
def load_package(package: str) -> dict:
    repo_module = importlib.import_module(f"{BASE_MODULE}.{package}.repository.trade_repository")                                                       # Repository 모듈
    search_module = importlib.import_module(f"{BASE_MODULE}.{package}.service.trade_search_service")                                                    # Corpus·rrf_fusion 모듈
    usage_module = importlib.import_module(f"{BASE_MODULE}.{package}.service.data_usage_service")                                                       # 데이터 사용 정책 상수
    config_module = importlib.import_module(f"{BASE_MODULE}.{package}.config")                                                                          # 검색 상한 상수
    repository = repo_module.TradeRepository()                                                                                                          # 패키지 고유 Repository
    original = repository.select                                                                                                                        # 감싸기 전의 실제 select

    def measured(name: str, parameters: dict | None = None) -> list[dict]:
        started = time.perf_counter()                                                                                                                   # 호출 시작 시각
        rows = original(name, parameters)                                                                                                               # 실제 DB 조회(수정 없음)
        CALLS.append({"stage": STAGE["name"], "name": name, "ms": round((time.perf_counter() - started) * 1000, 2),
                      "rows": len(rows), "bytes": json_size(rows)})                                                                                     # 호출 기록
        return rows

    repository.select = measured                                                                                                                        # 인스턴스에만 적용(소스 변경 없음)
    constants = {key: getattr(config_module, key, None) for key in ("SEARCH_TOP_K", "FUSED_TOP_K", "RRF_C", "MAX_CASES", "MAX_RULES",
                                                                    "HS_NAME_TOP_K", "MAX_GRAPH_START", "GRAPH_PATH_LIMIT")}                            # 검색 상한
    return {"name": package, "repo": repository, "search": search_module, "usage": usage_module, "constants": constants}


def stage(name: str) -> None:
    STAGE["name"] = name                                                                                                                                # 이후 호출 기록에 붙일 단계 이름


def calls_since(start: int) -> list[dict]:
    return CALLS[start:]                                                                                                                                # 특정 시점 이후의 호출 기록


def policy_sources(ctx: dict, policy: object) -> dict[str, list[str]]:
    usage = ctx["usage"]                                                                                                                                # 정책 종류·경로 상수 모듈
    return {"decision_rag": policy.allowed(usage.CLSF_DECISION, usage.RAG_PATH),                                                                        # load_chunks 가 쓰는 결정 원천
            "rule_rag": policy.allowed(usage.RULE_DOC, usage.RAG_PATH),                                                                                 # load_chunks 가 쓰는 규정 원천
            "decision_vector": policy.allowed(usage.CLSF_DECISION, usage.RAG_PATH, usage.EMBEDDING_PATH),                                               # 벡터 검색 결정 원천
            "rule_vector": policy.allowed(usage.RULE_DOC, usage.RAG_PATH, usage.EMBEDDING_PATH),                                                        # 벡터 검색 규정 원천
            "hs_code": policy.allowed(usage.HS_CODE, usage.SQL_PATH, usage.RAG_PATH)}                                                                   # HS 품명 원천


# ==============================================================
# 저장된 청크 임베딩을 읽는다(프록시 질의 벡터). DB 읽기 전용 조회이며 API 를 호출하지 않는다
# ==============================================================
def read_embedding(ctx: dict, chunk_id: str) -> list[float]:
    repository = ctx["repo"]                                                                                                                            # 해당 패키지 Repository
    if PACKAGES[ctx["name"]] == "oracle":                                                                                                               # Oracle 패키지
        sys.path.insert(0, str(PROJECT_ROOT / "database" / "oracle" / "tools"))                                                                         # 공통 접속 헬퍼 경로
        from oracle_connect import connect_app                                                                                                          # 읽기용 접속 함수
        doc_id, number = chunk_id.rsplit(":", 1)                                                                                                        # 'DOC:번호' 분리
        connection = connect_app()                                                                                                                      # 읽기 전용으로만 사용
        try:
            cursor = connection.cursor()                                                                                                                # 커서
            cursor.execute("SET TRANSACTION READ ONLY")                                                                                                 # 읽기 전용 트랜잭션
            cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK WHERE DOC_ID = :D AND SEM_CHUNK_NO = :N",
                           {"D": doc_id, "N": int(number)})                                                                                             # 청크 한 건의 저장 임베딩
            return list(cursor.fetchone()[0])                                                                                                           # float 목록
        finally:
            connection.close()                                                                                                                          # 접속 종료
    session = repository.session                                                                                                                        # Neo4j Mapper 래퍼
    with session.driver.session(database=session.database, default_access_mode="READ") as neo:                                                          # 읽기 모드 세션
        return list(neo.execute_read(lambda tx: tx.run("MATCH (c:TCA_CHUNK {chunk_id: $id}) RETURN c.embedding AS e", id=chunk_id).single()["e"]))


# ==============================================================
# plan: 문항·프록시 벡터·데이터 상태·소스 커밋을 한 파일로 고정한다 (이후 모든 측정이 같은 파일을 읽는다)
# ==============================================================
def command_plan(args: argparse.Namespace) -> None:
    out = run_dir(args.run_id)                                                                                                                          # 원시 결과 폴더
    questions = select_questions()                                                                                                                      # 평가 문항 선정
    ctx = load_package("simple_project")                                                                                                                # 프록시 선정 기준 패키지(키워드 순위는 4개 패키지가 같아야 한다)
    repository = ctx["repo"]                                                                                                                            # Oracle Repository
    policy = repository.load_policy()                                                                                                                   # 데이터 사용 정책
    corpus = ctx["search"].Corpus(repository.load_chunks(policy), repository.load_hs_headings(policy, AS_OF))                                           # 검색 코퍼스
    proxies: dict[str, dict] = {}                                                                                                                       # {문항 ID: {종류: 프록시 청크 ID 또는 None}}

    for item in questions:                                                                                                                              # 문항마다 종류별 프록시 선정
        proxies[item["id"]] = {}
        for kind in KINDS:
            ids = corpus.search_chunks(item["question"], kind, 1)                                                                                       # 선정 방법: 질문 원문 BM25 1위 청크
            proxies[item["id"]][kind] = ids[0] if ids else None                                                                                         # 1위가 없으면 벡터 시험을 건너뜀

    repository.close()                                                                                                                                  # 접속 종료
    plan = {"run_id": args.run_id, "created_at": datetime.now().isoformat(timespec="seconds"), "as_of": AS_OF, "questions": questions,
            "proxy_vector_selection": "질문 원문 BM25(Kiwi+BM25Okapi) 1위 청크의 저장 임베딩. 종류(결정·규정)별 1개. API 호출 없음.",
            "proxy_vectors": proxies, "state": state_snapshot(), "environment": {"python": platform.python_version(), "platform": platform.platform()}}
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")                                                    # 고정된 계획 저장
    print(f"plan saved: {out / 'plan.json'} questions={len(questions)}")


# ==============================================================
# reuse: 이미 공개한 측정 결과 JSON 의 문항·프록시 벡터 ID·기준일을 그대로 가져와 새 실행의 계획으로 고정한다
# 프록시를 다시 선정하지 않으므로 키워드 엔진을 바꿔도 같은 입력으로 비교할 수 있다. 데이터·소스 상태는 새로 기록한다
# ==============================================================
def command_reuse(args: argparse.Namespace) -> None:
    source = Path(args.source_json)                                                                                                                     # 기준값 JSON(수정하지 않음)
    base = json.loads(source.read_text(encoding="utf-8"))                                                                                               # 기준 계획과 결과
    out = run_dir(args.run_id)                                                                                                                          # 새 실행 폴더
    if (out / "plan.json").exists():                                                                                                                    # 기존 계획은 덮어쓰지 않는다
        raise SystemExit(f"이미 있는 계획입니다: {out / 'plan.json'}")
    plan = {"run_id": args.run_id, "created_at": datetime.now().isoformat(timespec="seconds"), "as_of": base["as_of"],
            "questions": base["questions"], "proxy_vector_selection": base["proxy_vector_selection"], "proxy_vectors": base["proxy_vectors"],
            "reused_from": {"file": source.name, "sha256": sha256_of(source), "run_id": base["run_id"]},                                                # 재사용한 기준값의 출처와 해시
            "state": state_snapshot(), "environment": {"python": platform.python_version(), "platform": platform.platform()}}                           # 이번 실행의 상태
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")                                                    # 재사용 계획 저장
    print(f"plan reused: {out / 'plan.json'} questions={len(plan['questions'])} base_run={base['run_id']}")


def run_dir(run_id: str) -> Path:
    path = PROJECT_ROOT / "logs" / "trade_compliance_assistant" / "baseline" / run_id                                                                   # 원시 결과(Git 제외)
    path.mkdir(parents=True, exist_ok=True)                                                                                                             # 새 실행 폴더 생성(기존 파일은 덮어쓰지 않음)
    return path


# ==============================================================
# 데이터 상태·소스 상태 기록: 커밋, 변경 파일, 소스 해시, 질문 세트 해시, DB 규모, 허용 원천, 검색 상한
# ==============================================================
def state_snapshot() -> dict:
    state: dict = {"git_commit": git("rev-parse", "HEAD"), "git_dirty_trade_files": git("status", "--short", "--", "src/trade_compliance_assistant").splitlines()}
    state["question_set_sha256"] = {name: sha256_of(path) for name, path in QUESTION_FILES.items()}                                                     # 문항 파일 해시
    state["source_sha256"] = {}                                                                                                                         # 패키지별 검색 관련 소스 해시
    state["constants"] = {}                                                                                                                             # 패키지별 검색 상한
    state["allowed_sources"] = {}                                                                                                                       # 패키지별 허용 원천 ID

    for package in PACKAGES:                                                                                                                            # 네 패키지
        ctx = load_package(package)                                                                                                                     # 모듈 준비
        folder = PACKAGE_ROOT / package                                                                                                                 # 패키지 폴더
        files = [folder / "config.py", folder / "service" / "trade_search_service.py", folder / "repository" / "trade_repository.py",
                 folder / "repository" / ("trade_repository.sql" if PACKAGES[package] == "oracle" else "trade_repository.cypher")]                      # 검색 관련 소스
        state["source_sha256"][package] = {str(f.relative_to(PACKAGE_ROOT)).replace("\\", "/"): sha256_of(f) for f in files}                            # 해시
        state["constants"][package] = ctx["constants"]                                                                                                  # 검색 상한
        policy = ctx["repo"].load_policy()                                                                                                              # 정책
        state["allowed_sources"][package] = policy_sources(ctx, policy) | {"policy_signature": str(policy.signature)}                                   # 허용 원천
        ctx["repo"].close()                                                                                                                             # 접속 종료
    state["db"] = db_state()                                                                                                                            # DB 규모
    return state


def db_state() -> dict:
    sys.path.insert(0, str(PROJECT_ROOT / "database" / "oracle" / "tools"))                                                                             # 공통 접속 헬퍼 경로
    from oracle_connect import connect_app                                                                                                              # 읽기용 접속 함수
    info: dict = {}                                                                                                                                     # Oracle·Neo4j 규모
    connection = connect_app()                                                                                                                          # 읽기 전용으로만 사용
    try:
        cursor = connection.cursor()                                                                                                                    # 커서
        cursor.execute("SET TRANSACTION READ ONLY")                                                                                                     # 읽기 전용 트랜잭션
        cursor.execute("SELECT VERSION_FULL FROM PRODUCT_COMPONENT_VERSION")                                                                            # 버전
        info["oracle_version"] = cursor.fetchone()[0]                                                                                                   # 예: 23.26.4.1.0
        for table in ("TCA_DOC_SEM_CHUNK", "TCA_CLSF_DCSN", "TCA_CLSF_DCSN_ITEM", "TCA_TARIFF_ENTRY", "TCA_HS_CD"):                                     # 검색·조회 대상 테이블
            cursor.execute(f"SELECT COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.{table}")                                                                  # 행 수
            info[f"oracle_{table}"] = cursor.fetchone()[0]                                                                                              # 행 수 기록
    finally:
        connection.close()                                                                                                                              # 접속 종료
    ctx = load_package("simple_project_graph")                                                                                                          # Neo4j 접근용
    session = ctx["repo"].session                                                                                                                       # Neo4j 래퍼
    with session.driver.session(database=session.database, default_access_mode="READ") as neo:                                                          # 읽기 모드
        info["neo4j_version"] = neo.execute_read(lambda tx: tx.run("CALL dbms.components() YIELD name, versions RETURN versions[0] AS v LIMIT 1").single()["v"])
        info["neo4j_tca_nodes"] = neo.execute_read(lambda tx: tx.run("MATCH (n:TCA_NODE) RETURN count(n) AS c").single()["c"])                          # TCA_ 노드 수
        info["neo4j_tca_relationships"] = neo.execute_read(lambda tx: tx.run("MATCH (:TCA_NODE)-[r]->(:TCA_NODE) RETURN count(r) AS c").single()["c"])  # TCA_ 관계 수
        info["neo4j_chunk_embeddings"] = neo.execute_read(lambda tx: tx.run("MATCH (c:TCA_CHUNK) WHERE c.embedding IS NOT NULL RETURN count(c) AS c").single()["c"])
    ctx["repo"].close()                                                                                                                                 # 접속 종료
    return info


# ==============================================================
# 한 패키지를 준비한다: 정책 읽기, 코퍼스(청크·품명 적재 + Kiwi·BM25 색인) 만들기. 단계별 시간을 반환한다
# ==============================================================
def prepare(ctx: dict) -> dict:
    repository = ctx["repo"]                                                                                                                            # 패키지 Repository
    timing: dict = {}                                                                                                                                   # 준비 단계별 시간(ms)·행 수·크기
    stage("prepare_policy")                                                                                                                             # 호출 기록 단계
    started = time.perf_counter()                                                                                                                       # 정책 읽기 시작
    policy = repository.load_policy()                                                                                                                   # 데이터 사용 정책
    timing["policy_ms"] = round((time.perf_counter() - started) * 1000, 1)                                                                              # 정책 시간
    stage("prepare_chunks")                                                                                                                             # 호출 기록 단계
    mark = len(CALLS)                                                                                                                                   # 이 단계의 호출 구분점
    started = time.perf_counter()                                                                                                                       # 청크 적재 시작
    chunks = repository.load_chunks(policy)                                                                                                             # 검색 대상 청크 전체
    timing["load_chunks_ms"] = round((time.perf_counter() - started) * 1000, 1)                                                                         # 청크 적재 시간
    timing["load_chunks_rows"] = len(chunks)                                                                                                            # 청크 행 수
    timing["load_chunks_bytes"] = sum(c["bytes"] for c in calls_since(mark))                                                                            # 청크 적재 크기
    stage("prepare_headings")                                                                                                                           # 호출 기록 단계
    mark = len(CALLS)                                                                                                                                   # 이 단계의 호출 구분점
    started = time.perf_counter()                                                                                                                       # 품명 적재 시작
    headings = repository.load_hs_headings(policy, AS_OF)                                                                                               # 고정 기준일의 HS 품명
    timing["load_headings_ms"] = round((time.perf_counter() - started) * 1000, 1)                                                                       # 품명 적재 시간
    timing["load_headings_rows"] = len(headings)                                                                                                        # 품명 행 수
    timing["load_headings_bytes"] = sum(c["bytes"] for c in calls_since(mark))                                                                          # 품명 적재 크기
    started = time.perf_counter()                                                                                                                       # 코퍼스 생성 시작
    corpus = ctx["search"].Corpus(chunks, headings)                                                                                                     # Kiwi 초기화와 BM25 색인 생성(두 색인)
    timing["corpus_build_ms"] = round((time.perf_counter() - started) * 1000, 1)                                                                        # 코퍼스 생성 시간
    ctx.update({"policy": policy, "corpus": corpus})                                                                                                    # 이후 측정에서 재사용
    return timing


# ==============================================================
# 비교 질문의 matching_hits 측정: 이전 방식(후보 결정마다 원문 조회)과 현재 방식(후보 전체 일괄 조회)을 같은 입력으로 실행한다
# 이전 방식은 통합 전 matching_hits 의 반복문을 그대로 옮긴 것이며, 현재 방식은 서비스의 실제 matching_hits 다. 둘 다 실제 DB 를 호출한다.
# ==============================================================
def measure_matching(ctx: dict, item: dict, case_ids: list[str]) -> dict:
    repository, corpus, policy, search = ctx["repo"], ctx["corpus"], ctx["policy"], ctx["search"]                                                       # 준비된 객체
    service = search.TradeSearchService(None, repository, policy)                                                                                       # 실제 서비스(질문 벡터를 만들지 않으므로 모델 접속 없음)
    service._corpus = corpus                                                                                                                            # 측정에 쓰는 코퍼스를 그대로 사용
    hits = [dict(corpus.by_id[chunk_id]) for chunk_id in case_ids if chunk_id in corpus.by_id]                                                          # 검색 순위대로의 청크 후보
    result: dict = {}
    for target in MATCH_TARGETS[item["id"]]:                                                                                                            # 비교 대상마다
        noun = search.head_noun(corpus.kiwi, target)                                                                                                    # 원문과 대조할 핵심 명사
        stage("matching_legacy")                                                                                                                        # 호출 기록 단계
        mark, started = len(CALLS), time.perf_counter()                                                                                                 # 이전 방식 시작
        matched: dict[str, dict] = {}                                                                                                                   # 품명이 확인된 결정
        for hit in hits:                                                                                                                                # 순위 높은 후보부터
            decision = hit["classification_decision_id"]                                                                                                # 청크의 결정 ID
            if not decision or decision in matched:                                                                                                     # 결정 없음·이미 확인
                continue
            documents = repository.decision_documents(policy, [decision])                                                                               # 후보마다 원문 조회(이전 방식)
            if documents and search.mentions(documents[0], noun):                                                                                       # 품명 확인
                matched[decision] = hit
            if len(matched) == search.TARGET_TOP_K:                                                                                                     # 대상별 상한
                break
        old = {"calls": len(calls_since(mark)), "rows": sum(c["rows"] for c in calls_since(mark)), "bytes": sum(c["bytes"] for c in calls_since(mark)), "ms": round((time.perf_counter() - started) * 1000, 2), "decisions": list(matched)}  # 이전 방식 결과
        stage("matching_batch")                                                                                                                         # 호출 기록 단계
        mark, started = len(CALLS), time.perf_counter()                                                                                                 # 현재 방식 시작
        new_hits = service.matching_hits(None, target, hits)                                                                                            # 서비스의 실제 구현(분석 객체는 사용하지 않음)
        new = {"calls": len(calls_since(mark)), "rows": sum(c["rows"] for c in calls_since(mark)), "bytes": sum(c["bytes"] for c in calls_since(mark)), "ms": round((time.perf_counter() - started) * 1000, 2),
               "decisions": [hit["classification_decision_id"] for hit in new_hits]}                                                                    # 현재 방식 결과
        result[target] = {"legacy": old, "batch": new, "same": old["decisions"] == new["decisions"]}                                                    # 두 방식의 일치 여부
    return result


# ==============================================================
# 문항 하나의 검색 단계를 한 번 수행한다. 각 단계의 시간과 결과를 담아 반환한다
# 단계: BM25(키워드) -> 벡터(프록시 질의 벡터) -> RRF -> 근거 선택 -> 상세 조회 -> HS 후보 풀 -> (직접 관세율) -> (관계 탐색)
# ==============================================================
def measure_question(ctx: dict, item: dict, proxy: dict, vectors: dict) -> dict:
    repository, corpus, policy = ctx["repo"], ctx["corpus"], ctx["policy"]                                                                              # 준비된 객체
    constants = ctx["constants"]                                                                                                                        # 검색 상한
    search_top, fused_top = constants["SEARCH_TOP_K"], constants["FUSED_TOP_K"]                                                                         # 후보 수
    rrf_c = constants["RRF_C"]                                                                                                                          # RRF 상수
    result: dict = {"id": item["id"], "kinds": {}, "ms": {}}                                                                                            # 문항 결과
    words = corpus.keywords(item["question"])                                                                                                           # BM25 질의어(Kiwi 형태소·불용어 제거)
    result["keywords"] = words                                                                                                                          # 질의어 기록
    scores = corpus.chunk_index.get_scores(words) if words and corpus.chunk_index is not None else None                                                 # 청크별 BM25 점수(기록용)
    mark_total = len(CALLS)                                                                                                                             # 문항 전체 호출 구분점
    ms = {"bm25": 0.0, "vector": 0.0, "fused": 0.0, "rrf": 0.0, "detail": 0.0, "hs_pool": 0.0, "tariff": 0.0, "graph": 0.0}                             # 단계별 합계(ms)

    integrated = ctx.get("engine") == "integrated"                                                                                                      # 통합 쿼리(검색·RRF 를 DB 한 번에) 측정 여부
    single = ctx.get("single_vector", False) or integrated                                                                                              # 사례·규정에 같은 질의 벡터 하나를 쓰는지(실제 서비스와 같음)
    keyword_all: dict[str, list[str]] = {}                                                                                                              # 통합 쿼리에 전달할 종류별 BM25 순위
    fused_rows: dict[str, list[dict]] = {}                                                                                                              # 통합 쿼리 결과(종류별 RRF 상위 후보)

    if integrated:                                                                                                                                      # BM25 는 Python, 나머지는 DB 한 번
        started = time.perf_counter()                                                                                                                   # BM25 시작
        keyword_all = {kind: corpus.search_chunks(item["question"], kind, search_top) for kind in KINDS}                                                # 종류별 BM25 상위 후보
        ms["bm25"] += (time.perf_counter() - started) * 1000                                                                                            # BM25 시간
        stage("fused")                                                                                                                                  # 호출 기록 단계
        started = time.perf_counter()                                                                                                                   # 통합 쿼리 시작
        fused_rows = repository.fused_chunks(policy, vectors[proxy[KINDS[0]]], keyword_all, search_top, fused_top)                                      # 코사인·RRF·상위 후보 선정(DB 한 번)
        ms["fused"] += (time.perf_counter() - started) * 1000                                                                                           # 통합 쿼리 시간

    for kind in KINDS:                                                                                                                                  # 결정 사례, 해석 규정
        entry: dict = {}                                                                                                                                # 종류별 결과
        started = time.perf_counter()                                                                                                                   # BM25 시작
        keyword_ids = keyword_all[kind] if integrated else corpus.search_chunks(item["question"], kind, search_top)                                     # BM25 상위 후보(점수 양수만)
        ms["bm25"] += 0 if integrated else (time.perf_counter() - started) * 1000                                                                       # BM25 시간(통합은 위에서 측정)
        index_of = {chunk["chunk_id"]: i for i, chunk in enumerate(corpus.chunks)}                                                                      # 점수 조회용 위치
        entry["keyword"] = [[cid, round(float(scores[index_of[cid]]), 4)] for cid in keyword_ids] if scores is not None else []                         # (청크, BM25 점수)
        proxy_id = proxy.get(KINDS[0] if single else kind)                                                                                              # 고정된 프록시 청크
        entry["proxy_chunk"] = proxy_id                                                                                                                 # 프록시 청크 ID(전후 비교용 고정값)
        vector_pairs: list[tuple[str, float]] = []                                                                                                      # (청크, 코사인 유사도)

        if proxy_id and not integrated:                                                                                                                 # 프록시 벡터가 있는 경우만 벡터 시험(통합은 위에서 수행)
            stage("vector")                                                                                                                             # 호출 기록 단계
            started = time.perf_counter()                                                                                                               # 벡터 검색 시작
            vector_pairs = repository.search_chunks_by_vector(policy, vectors[proxy_id], kind, search_top)                                              # DB 벡터 검색
            ms["vector"] += (time.perf_counter() - started) * 1000                                                                                      # 벡터 시간
        entry["vector"] = [[cid, round(sim, 6)] for cid, sim in vector_pairs]                                                                           # 벡터 순위와 유사도
        if integrated:                                                                                                                                  # DB 가 계산한 RRF 결과 사용
            entry["rrf"] = [[row["chunk_id"], row["vector_rank"], row["keyword_rank"], round(row["rrf_score"], 6)] for row in fused_rows[kind]]         # (청크, 벡터 순위, 키워드 순위, RRF 점수)
        else:                                                                                                                                           # 기존 Python RRF
            vector_ids = [cid for cid, _ in vector_pairs if cid in corpus.by_id]                                                                        # 코퍼스에 있는 청크만(서비스 search 와 같은 조건)
            started = time.perf_counter()                                                                                                               # RRF 시작
            fused = ctx["search"].rrf_fusion([vector_ids, keyword_ids], fused_top)                                                                      # 기존 RRF(Python)
            ms["rrf"] += (time.perf_counter() - started) * 1000                                                                                         # RRF 시간
            entry["rrf"] = [[cid, vector_ids.index(cid) + 1 if cid in vector_ids else None, keyword_ids.index(cid) + 1 if cid in keyword_ids else None,
                             round((1 / (rrf_c + vector_ids.index(cid) + 1) if cid in vector_ids else 0) + (1 / (rrf_c + keyword_ids.index(cid) + 1) if cid in keyword_ids else 0), 6)]
                            for cid in fused]                                                                                                           # (청크, 벡터 순위, 키워드 순위, RRF 점수 = 순위로 계산)
        entry["keyword_only_rrf"] = [cid for cid in ctx["search"].rrf_fusion([keyword_ids], fused_top)]                                                 # 벡터 없이 키워드만의 순위(실제 질문 기반 결과)
        result["kinds"][kind] = entry                                                                                                                   # 종류별 결과 저장

    # ---------- 근거 선택과 상세 조회 ----------
    decision_entry = result["kinds"][KINDS[0]]                                                                                                          # 결정 사례 결과
    for source in ("rrf", "keyword_only"):                                                                                                              # 프록시 RRF 결과와 키워드만의 결과 각각에서 근거를 고른다
        ordered = [row[0] for row in decision_entry["rrf"]] if source == "rrf" else decision_entry["keyword_only_rrf"]                                  # 청크 순서
        ids: list[str] = []                                                                                                                             # 결정 ID(순위 순, 중복 제거)
        for chunk_id in ordered:                                                                                                                        # 순위대로
            decision_id = corpus.by_id[chunk_id].get("classification_decision_id")                                                                      # 청크가 속한 결정
            if decision_id and decision_id not in ids:                                                                                                  # 같은 결정의 청크는 하나로 센다
                ids.append(decision_id)
        decision_entry[f"selected_decision_ids_{source}"] = ids[:constants["MAX_CASES"]]                                                                # 근거로 쓰는 결정 ID
    rule_entry = result["kinds"][KINDS[1]]                                                                                                              # 해석 규정 결과
    rule_entry["selected_rule_chunks"] = [row[0] for row in rule_entry["rrf"]][:constants["MAX_RULES"]]                                                 # 근거로 쓰는 규정 청크
    stage("detail")                                                                                                                                     # 호출 기록 단계
    started = time.perf_counter()                                                                                                                       # 상세 조회 시작
    documents = repository.decision_documents(policy, decision_entry["selected_decision_ids_rrf"])                                                      # 결정 원문·품목 조회
    ms["detail"] += (time.perf_counter() - started) * 1000                                                                                              # 상세 조회 시간
    result["detail"] = {"decisions": len(documents), "decided_hs6": sorted({code for doc in documents for code in doc["decision"]["decided_hs6"] if code}),
                        "entry_nos": [doc["decision"]["entry_no"] for doc in documents]}                                                                # 상세 조회 결과 요약
    if ctx.get("matching") and item["id"] in MATCH_TARGETS:                                                                                             # 비교 질문이면 matching_hits 경로 측정
        result["matching"] = measure_matching(ctx, item, [row[0] for row in decision_entry["rrf"]])                                                     # 후보 청크는 이번 문항의 RRF 결과
    stage("hs_pool")                                                                                                                                    # 호출 기록 단계
    started = time.perf_counter()                                                                                                                       # HS 후보 풀 시작
    heading_codes = corpus.search_headings(item["question"], constants["HS_NAME_TOP_K"])                                                                # 품명 BM25 후보
    ms["hs_pool"] += (time.perf_counter() - started) * 1000                                                                                             # 품명 검색 시간
    result["hs_pool"] = {"from_decisions": result["detail"]["decided_hs6"], "from_headings": heading_codes,
                         "union": sorted(set(result["detail"]["decided_hs6"]) | set(heading_codes))}                                                    # 사례 결정 HS6 + 품명 검색 HS6

    # ---------- 직접 관세율(질문에 HS 번호가 있는 경우) ----------
    match = re.search(r"HSK?\s*(\d{6,10})", item["question"])                                                                                           # 질문에 적힌 HS·HSK 번호
    if match:
        stage("tariff")                                                                                                                                 # 호출 기록 단계
        started = time.perf_counter()                                                                                                                   # 관세율 조회 시작
        grouped = repository.rates_for(policy, ["KOR"], [match.group(1)[:6]], AS_OF)                                                                    # 한국 관세율(고정 기준일)
        ms["tariff"] += (time.perf_counter() - started) * 1000                                                                                          # 관세율 시간
        rows = [row for rates in grouped.values() for row in rates]                                                                                     # 세율 행
        per_code: dict[str, int] = {}                                                                                                                   # 세번별 행 수
        for row in rows:                                                                                                                                # 행마다
            code = row["national_code_raw"] if isinstance(row, dict) else row.national_code_raw                                                         # 국가 세번
            per_code[code] = per_code.get(code, 0) + 1                                                                                                  # 건수 누적
        result["tariff"] = {"hs": match.group(1), "rows": len(rows), "per_national_code": per_code, "bytes": json_size(rows)}                           # 관세율 결과 요약

    # ---------- 관계 탐색(그래프 패키지의 E1-G 문항) ----------
    suffix = item["id"].split("-")[-1]                                                                                                                  # 'E1-G-02' 의 '02'
    if PACKAGES[ctx["name"]] == "neo4j" and item["id"].startswith("E1-G-") and suffix in TRAVERSAL_BY_SUFFIX:
        name = TRAVERSAL_BY_SUFFIX[suffix]                                                                                                              # 고정 Cypher 이름
        usage = ctx["usage"]                                                                                                                            # 정책 상수
        decision_sources = policy.allowed(usage.CLSF_DECISION, usage.RAG_PATH, usage.GRAPH_PATH)                                                        # 허용 결정 원천
        entries = [int(n) for n in re.findall(r"연번\s*(\d+)", item["question"])]                                                                         # 질문의 시작 연번
        parameters = {"limit": ctx["constants"]["GRAPH_PATH_LIMIT"], "decision_sources": decision_sources}                                              # 공통 바인드
        if name in ("reclassification", "same_hs6"):                                                                                                    # 시작 연번 기반
            parameters["entries"] = entries
        elif name == "same_rule":                                                                                                                       # 질문의 규정 인용 기반
            parameters["rule_sources"] = policy.allowed(usage.RULE_DOC, usage.RAG_PATH, usage.GRAPH_PATH)                                               # 허용 규정 원천
            parameters["locators"] = [unit for unit, _ in ctx["search"].cited_rules(item["question"])]                                                  # 규정 위치
            parameters["entries"] = []                                                                                                                  # 규정이 있으면 연번은 비움
        else:                                                                                                                                           # hs_hierarchy: 질문의 HS 번호 기반
            parameters["code_sources"] = policy.allowed(usage.HS_CODE, usage.RAG_PATH, usage.GRAPH_PATH)                                                # 허용 코드 원천
            parameters["codes"] = re.findall(r"HS\s*(\d{4,10})", item["question"])                                                                      # 시작 코드
        stage("graph")                                                                                                                                  # 호출 기록 단계
        started = time.perf_counter()                                                                                                                   # 탐색 시작
        rows = repository.select(name, parameters)                                                                                                      # 고정 Cypher 탐색
        ms["graph"] += (time.perf_counter() - started) * 1000                                                                                           # 탐색 시간
        result["graph"] = {"traversal": name, "start": {k: v for k, v in parameters.items() if k in ("entries", "locators", "codes")},
                           "paths": [[row["entry_no"], row["published_on"]] for row in rows], "bytes": json_size(rows)}                                 # 경로(도착 연번·공표일)

    mine = calls_since(mark_total)                                                                                                                      # 이 문항에서 발생한 DB 호출
    result["db_calls"] = {"count": len(mine), "by_stage": {s: sum(1 for c in mine if c["stage"] == s) for s in sorted({c["stage"] for c in mine})},
                          "rows": sum(c["rows"] for c in mine), "bytes": sum(c["bytes"] for c in mine)}                                                 # 호출 횟수·행 수·크기
    result["ms"] = {key: round(value, 2) for key, value in ms.items()}                                                                                  # 단계별 시간 합계
    result["quality"] = quality_of(item, result, corpus)                                                                                                # 기대 연번·코드 대비 위치(기존 평가 기준 그대로)
    return result


# ==============================================================
# 기존 질문 세트의 기대값(결정 연번, HS6)이 검색·근거·HS 풀에 있는지 기록한다 (기준을 바꾸거나 완화하지 않음)
# ==============================================================
def quality_of(item: dict, result: dict, corpus: object) -> dict:
    decision_entry = result["kinds"][KINDS[0]]                                                                                                          # 결정 사례 결과
    quality: dict = {}                                                                                                                                  # 기대값별 위치
    if item["expected_entries"]:                                                                                                                        # 기대 결정 연번이 있는 문항
        keyword_entries = [int(corpus.by_id[cid]["classification_decision_id"][-6:]) for cid, _ in decision_entry["keyword"]
                           if corpus.by_id[cid].get("classification_decision_id")]                                                                      # 키워드 순위 청크가 속한 결정의 연번(결정 ID 끝 6자리)
        quality["expected_entries"] = item["expected_entries"]                                                                                          # 기대 연번
        quality["keyword_top20_hit"] = [n in keyword_entries for n in item["expected_entries"]]                                                         # 키워드 상위 20 포함 여부
        quality["selected_case_hit_keyword_only"] = [f"20261211_{n:06d}" in decision_entry["selected_decision_ids_keyword_only"] for n in item["expected_entries"]]  # 키워드만으로 근거 포함
        quality["selected_case_hit_proxy_rrf"] = [n in result["detail"]["entry_nos"] for n in item["expected_entries"]]                                 # 프록시 RRF 근거 포함
    if item["expected_codes"]:                                                                                                                          # 기대 HS6 가 있는 문항
        quality["expected_codes"] = item["expected_codes"]                                                                                              # 기대 HS6
        quality["hs_pool_hit"] = [code in result["hs_pool"]["union"] for code in item["expected_codes"]]                                                # HS 후보 풀 포함 여부
    return quality


# ==============================================================
# run: 한 패키지를 측정한다. warm 은 같은 프로세스에서 반복, cold 는 새 프로세스의 첫 요청까지 포함한다
# ==============================================================
def command_run(args: argparse.Namespace) -> None:
    out = run_dir(args.run_id)                                                                                                                          # 원시 결과 폴더
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))                                                                                  # 고정된 계획
    ctx = load_package(args.package)                                                                                                                    # 패키지 준비
    ctx.update({"engine": args.engine, "single_vector": args.single_vector, "matching": args.matching})                                                 # 측정 방식 지정
    started = time.perf_counter()                                                                                                                       # 전체 시작
    timing = prepare(ctx)                                                                                                                               # 정책·청크·품명 적재와 코퍼스 생성
    vectors: dict[str, list[float]] = {}                                                                                                                # 프록시 청크 ID -> 저장 임베딩
    for per_question in plan["proxy_vectors"].values():                                                                                                 # 고정된 프록시 청크 전체
        for chunk_id in per_question.values():
            if chunk_id and chunk_id not in vectors:                                                                                                    # 한 번만 읽음(측정 시간에 넣지 않음)
                vectors[chunk_id] = read_embedding(ctx, chunk_id)
    results: dict = {"package": args.package, "mode": args.mode, "prepare": timing, "questions": {}}                                                    # 결과 모음
    questions = plan["questions"][: args.limit] if args.limit else plan["questions"]                                                                    # 시험용 개수 제한(생략 시 전체)
    reps = args.reps if args.mode == "warm" else 1                                                                                                      # cold 는 한 번

    for item in questions:                                                                                                                              # 문항마다
        runs = []                                                                                                                                       # 반복 결과
        for _ in range(reps):                                                                                                                           # 반복 측정
            runs.append(measure_question(ctx, item, plan["proxy_vectors"][item["id"]], vectors))
        first = runs[0]                                                                                                                                 # 첫 반복을 대표 결과로 저장
        same = all(strip_time(r) == strip_time(first) for r in runs)                                                                                    # 반복 간 결과 일치 여부(결정성)
        first["repeat"] = {"reps": reps, "deterministic": same,
                           "ms_median": {key: median([r["ms"][key] for r in runs]) for key in first["ms"]},
                           "ms_min": {key: min(r["ms"][key] for r in runs) for key in first["ms"]},
                           "ms_max": {key: max(r["ms"][key] for r in runs) for key in first["ms"]},
                           "db_calls_each": [r["db_calls"]["count"] for r in runs]}                                                                     # 반복 요약
        results["questions"][item["id"]] = first                                                                                                        # 문항 결과 저장

    results["total_ms"] = round((time.perf_counter() - started) * 1000, 1)                                                                              # 준비 포함 전체 시간
    ctx["repo"].close()                                                                                                                                 # 접속 종료
    suffix = "" if args.mode == "warm" else f"_{args.cold_index}"                                                                                       # cold 는 번호를 붙여 덮어쓰기 방지
    tag = "" if args.engine == "legacy" and not args.single_vector else f"_{args.engine}1v"
    tag += "_matching" if args.matching else ""                                                                                                         # 방식 표시(기존 파일명은 그대로)
    target = out / f"{args.package}{tag}_{args.mode}{suffix}.json"                                                                                      # 결과 파일
    if target.exists():                                                                                                                                 # 기존 결과는 덮어쓰지 않는다
        raise SystemExit(f"이미 있는 결과 파일입니다: {target}")
    target.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")                                                              # 원시 결과 저장
    print(f"saved {target}")


def strip_time(result: dict) -> dict:
    return {key: value for key, value in result.items() if key not in ("ms", "repeat", "db_calls")}                                                     # 시간 항목을 뺀 결정적 부분


# ==============================================================
# merge: 원시 결과를 공개용 요약 JSON 으로 합친다 (순위·점수·ID·건수·시간만, 원문·임베딩 없음)
# ==============================================================
def command_merge(args: argparse.Namespace) -> None:
    out = run_dir(args.run_id)                                                                                                                          # 원시 결과 폴더
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))                                                                                  # 고정된 계획
    summary: dict = {"run_id": args.run_id, "created_at": plan["created_at"], "as_of": plan["as_of"], "state": plan["state"],
                     "questions": [{k: v for k, v in q.items() if k != "question"} | {"question": q["question"]} for q in plan["questions"]],
                     "proxy_vector_selection": plan["proxy_vector_selection"], "proxy_vectors": plan["proxy_vectors"], "packages": {}}
    for package in PACKAGES:                                                                                                                            # 패키지별 결과
        entry: dict = {}                                                                                                                                # 패키지 요약
        warm = out / f"{package}_warm.json"                                                                                                             # 반복 측정 결과
        if warm.exists():
            entry["warm"] = json.loads(warm.read_text(encoding="utf-8"))
        colds = sorted(out.glob(f"{package}_cold_*.json"))                                                                                              # cold 반복 결과
        entry["cold"] = [{"prepare": json.loads(p.read_text(encoding="utf-8"))["prepare"], "total_ms": json.loads(p.read_text(encoding="utf-8"))["total_ms"]} for p in colds]
        summary["packages"][package] = entry                                                                                                            # 요약에 추가
    target = Path(args.output)                                                                                                                          # 공개 JSON 경로
    if target.exists():                                                                                                                                 # 기존 결과는 덮어쓰지 않는다
        raise SystemExit(f"이미 있는 결과 파일입니다: {target}")
    for allowed in summary["state"]["allowed_sources"].values():                                                                                        # 패키지별 허용 원천
        allowed["policy_signature"] = hashlib.sha256(allowed["policy_signature"].encode("utf-8")).hexdigest()[:16]                                      # 긴 정책 서명은 비교용 해시 앞 16자만 공개
    target.write_text(json.dumps(summary, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")                                                 # 공개 요약 저장(공백 없는 압축 JSON)
    print(f"merged {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)                                         # 하위 명령 파서
    sub = parser.add_subparsers(dest="command", required=True)                                                                                          # plan·run·merge
    plan_parser = sub.add_parser("plan")                                                                                                                # 문항·프록시·상태 고정
    plan_parser.add_argument("--run-id", required=True)                                                                                                 # 실행 식별자(폴더 이름)
    reuse_parser = sub.add_parser("reuse")                                                                                                              # 기준 계획 재사용
    reuse_parser.add_argument("--run-id", required=True)                                                                                                # 새 실행 식별자
    reuse_parser.add_argument("--source-json", required=True)                                                                                           # 재사용할 기준값 JSON 경로
    run_parser = sub.add_parser("run")                                                                                                                  # 패키지 측정
    run_parser.add_argument("--run-id", required=True)                                                                                                  # 실행 식별자
    run_parser.add_argument("--package", required=True, choices=list(PACKAGES))                                                                         # 측정 패키지
    run_parser.add_argument("--mode", required=True, choices=["warm", "cold"])                                                                          # 반복 측정 또는 새 프로세스 측정
    run_parser.add_argument("--reps", type=int, default=5)                                                                                              # warm 반복 횟수
    run_parser.add_argument("--limit", type=int, default=0)                                                                                             # 시험용 문항 수 제한(0 은 전체)
    run_parser.add_argument("--engine", choices=["legacy", "integrated"], default="legacy")                                                             # 검색 방식(기존 Python RRF / DB 통합 쿼리)
    run_parser.add_argument("--single-vector", action="store_true")
    run_parser.add_argument("--matching", action="store_true")                                                                                          # 비교 질문의 matching_hits 경로 측정                                                                                     # 사례·규정에 같은 프록시 벡터 하나 사용(통합 쿼리는 항상 적용)
    run_parser.add_argument("--cold-index", type=int, default=1)                                                                                        # cold 반복 번호
    merge_parser = sub.add_parser("merge")                                                                                                              # 공개 요약 생성
    merge_parser.add_argument("--run-id", required=True)                                                                                                # 실행 식별자
    merge_parser.add_argument("--output", required=True)                                                                                                # 공개 JSON 출력 경로
    args = parser.parse_args()                                                                                                                          # 인자 해석
    {"plan": command_plan, "reuse": command_reuse, "run": command_run, "merge": command_merge}[args.command](args)                                      # 선택한 명령 실행


if __name__ == "__main__":
    main()
