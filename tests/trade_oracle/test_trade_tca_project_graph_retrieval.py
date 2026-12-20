"""simple_project_graph 의 Neo4j Repository·Service 가 Oracle 원본(simple_project 의 Oracle Repository)과 같은 값을 돌려주는지 대조한다 (실제 DB 읽기 전용).

실행: TRADE_TCA_INTEGRATION=1 TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_tca_project_graph_retrieval.py -q
- 검증 대상은 simple_project_graph 의 실제 실행 경로(TradeRepository → TradeSearchService)다. 이 경로는 Neo4j 만 쓴다.
- 정답은 Oracle 원본이다: simple_project 패키지의 Oracle TradeRepository(전환 전 동작 기준)와 직접 쓴 읽기 전용 SQL 로 읽는다.
- 임베딩은 Oracle 에 저장된 기존 벡터만 질문 벡터로 쓰고 OpenAI 를 호출하지 않는다. Mock·Stub 을 쓰지 않는다.
- 표본: 세율은 HS 6자리 전수(품명 5,613건)를 일괄 조회해 대조하고, 결정 사례는 680건 전수를 대조한다.
  표본 추출은 벡터 검색(정렬된 청크에서 일정 간격 30건)과 세율 표시 문서(정렬된 HS6 에서 일정 간격 200건),
  같은 HS6 결정 탐색(정렬된 연번에서 60건)뿐이며 실행마다 같다.
"""

import array                                                                                                          # Oracle VECTOR 바인드용 float32 배열
import os                                                                                                             # 통합 시험 환경변수
import sys                                                                                                            # Oracle 접속 헬퍼 경로 추가
from decimal import Decimal                                                                                           # 숫자를 정확히 비교
from pathlib import Path                                                                                              # 저장소 경로 계산

import pytest                                                                                                         # Fixture·marker
from openai import OpenAI                                                                                             # 검색 Service 생성에 필요한 Client (이 시험에서는 호출하지 않는다)

ROOT = Path(__file__).resolve().parents[2]                                                                            # 저장소 루트
sys.path.insert(0, str(ROOT / "database" / "oracle" / "tools"))                                                       # oracle_connect 가 있는 폴더

from trade_compliance_assistant.simple_project.repository.trade_repository import TradeRepository as OracleRepository  # 비교 기준(Oracle)
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import TradeRepository              # 검증 대상(Neo4j)
from trade_compliance_assistant.simple_project_graph.service.data_usage_service import (CLSF_DECISION, GRAPH_PATH, HS_CODE,
                                                                                                    RAG_PATH, RULE_DOC)       # 정책 종류·경로 이름
from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import QuestionAnalysis        # 관세 조회 입력
from trade_compliance_assistant.simple_project_graph.service.trade_search_service import TradeSearchService          # 정책·기준일 판정과 관세 조회
from trade_compliance_assistant.tools.data_pipeline.build_tca_graph import open_cursor              # 읽기 전용 Oracle 커서 (감사·변환용 도구의 접속 헬퍼)

needs_db = pytest.mark.skipif(
    os.environ.get("TRADE_TCA_INTEGRATION") != "1" or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
    reason="TRADE_TCA_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 실제 Oracle·Neo4j 를 조회")
S = "TRADE_COMPLIANCE_ASSISTANT."                                                                                     # Oracle 업무 스키마 접두사
HSK = "20261211_000002"                                                                                               # 한국 HSK 2026 판본 ID
AS_OF = "20261218"                                                                                                    # 평가 기준일
BATCH = 500                                                                                                           # 세율 일괄 조회 한 번의 HS6 수


@pytest.fixture(scope="module")
def graph():
    repository = TradeRepository()
    yield repository
    repository.close()


@pytest.fixture(scope="module")
def oracle():
    return OracleRepository()


@pytest.fixture(scope="module")
def cursor():
    cur = open_cursor()
    yield cur
    cur.connection.close()


def rows(cur, sql: str, **binds) -> list[tuple]:
    cur.execute(sql, binds)
    return [tuple(str(v) if isinstance(v, Decimal) else v for v in row) for row in cur.fetchall()]


def sample(items: list, count: int) -> list:
    step = max(1, len(items) // count)                                                                                # 정렬된 목록에서 같은 간격으로 뽑음
    return items[::step][:count]


# ==============================================================
# 이용 정책·영역·출처·관세율 원천 파일: Oracle 과 같다
# ==============================================================
@needs_db
def test_policy_territories_sources_match_oracle(graph, oracle):
    key = lambda row: (row["source_artifact_id"], row["data_kind_cd"], row["usage_no"])
    from_graph = {key(row): row for row in graph.select("select_usage_policy")}
    from_oracle = {key(row): row for row in oracle.select("select_usage_policy")}
    assert from_graph.keys() == from_oracle.keys()                                                                    # 판정 이력 전체가 같다
    for item, row in from_oracle.items():
        assert {name: from_graph[item][name] for name in row} == row, item                                            # Oracle 이 가진 모든 열의 값이 같다
    assert graph.territories == oracle.territories and graph.sources == oracle.sources
    codes = list(oracle.territories)
    assert graph.tariff_artifacts(codes) == oracle.tariff_artifacts(codes)
    assert (graph.supported_territories(graph.load_policy(), AS_OF)
            == oracle.supported_territories(oracle.load_policy(), AS_OF) == {"KOR"})                                   # 관세율을 쓸 수 있는 영역은 한국뿐


# ==============================================================
# 검색 대상 청크 887건과 HS 6자리 품명 5,613건: 전수 같다
# ==============================================================
@needs_db
def test_chunks_and_headings_match_oracle(graph, oracle):
    chunks_graph, chunks_oracle = graph.load_chunks(graph.load_policy()), oracle.load_chunks(oracle.load_policy())
    assert len(chunks_oracle) == 887 and chunks_graph == chunks_oracle
    headings_graph = graph.load_hs_headings(graph.load_policy())
    headings_oracle = oracle.load_hs_headings(oracle.load_policy())
    assert len(headings_oracle) == 5613 and headings_graph == headings_oracle


# ==============================================================
# 관세율: 한국 HS 6자리 품명 5,613건 전수를 일괄 조회해 Oracle 기존 Repository 결과와 같은지 대조
# 기준일 두 개(평가일과 연중 과거일. 과거일은 유효 시작일이 확인된 세율만)
# ==============================================================
@needs_db
@pytest.mark.parametrize("as_of", [AS_OF, "20260630"])
def test_tariff_rates_for_every_hs6_match_oracle(graph, oracle, as_of):
    policy_graph, policy_oracle = graph.load_policy(), oracle.load_policy()
    codes = sorted({row["hs_code"] for row in graph.load_hs_headings(policy_graph)})
    total = 0

    for start in range(0, len(codes), BATCH):                                                                         # 일괄 조회: 500건씩
        part = codes[start:start + BATCH]
        found = graph.rates_for(policy_graph, ["KOR"], part, as_of)
        assert found == oracle.rates_for(policy_oracle, ["KOR"], part, as_of), (as_of, part[0])
        total += sum(len(entries) for entries in found.values())
    print(f"\n{as_of} 세율 행 {total} 건 (HS6 {len(codes)}개 전수) Oracle 과 일치")
    assert total > 100000


@needs_db
def test_tariff_documents_match_oracle(graph, oracle):
    codes = sample(sorted({row["hs_code"] for row in graph.load_hs_headings(graph.load_policy())}), 200)             # 표시 문서는 표본 200건
    from_graph = graph.rates_for(graph.load_policy(), ["KOR"], codes, AS_OF)
    from_oracle = oracle.rates_for(oracle.load_policy(), ["KOR"], codes, AS_OF)
    for code in codes:
        assert (graph.tariff_document("KOR", code, code, from_graph.get(("KOR", code), []))
                == oracle.tariff_document("KOR", code, code, from_oracle.get(("KOR", code), []))), code


# ==============================================================
# 결정 사례 680건 전수와 연번 조회가 Oracle 과 같다
# ==============================================================
@needs_db
def test_decisions_match_oracle(graph, oracle):
    ids = sorted({row["classification_decision_id"] for row in graph.load_chunks(graph.load_policy())
                  if row["classification_decision_id"]})
    assert len(ids) == 680
    assert graph.decision_documents(graph.load_policy(), ids) == oracle.decision_documents(oracle.load_policy(), ids)
    entries = [1, 57, 473, 660, 9999]
    assert (graph.decision_ids_by_entry(graph.load_policy(), entries)
            == oracle.decision_ids_by_entry(oracle.load_policy(), entries))


# ==============================================================
# 벡터 검색: Oracle 에 저장된 기존 임베딩을 질문 벡터로 써 상위 5건을 Oracle 정확 검색과 비교 (API 호출 없음)
# ==============================================================
@needs_db
def test_vector_search_matches_oracle(graph, cursor):
    vectors = rows(cursor, f"SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO, D.DOC_KIND, C.EMBEDDING FROM {S}TCA_DOC_SEM_CHUNK C "
                           f"JOIN {S}TCA_DOC D ON D.DOC_ID = C.DOC_ID WHERE C.EMBEDDING IS NOT NULL ORDER BY C.DOC_ID, C.SEM_CHUNK_NO")
    assert len(vectors) == 887
    policy, overlaps, first_hits = graph.load_policy(), [], 0

    for chunk_id, kind, vector in sample(vectors, 30):
        query = array.array("f", vector)
        want = [row[0] for row in rows(cursor, f"SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO FROM {S}TCA_DOC_SEM_CHUNK C JOIN {S}TCA_DOC D "
                                               f"ON D.DOC_ID = C.DOC_ID WHERE D.DOC_KIND = :k AND C.EMBEDDING IS NOT NULL "
                                               f"ORDER BY VECTOR_DISTANCE(C.EMBEDDING, :q, COSINE) FETCH EXACT FIRST 5 ROWS ONLY", k=kind, q=query)]
        got = [found for found, _ in graph.search_chunks_by_vector(policy, list(query), kind, 5)]
        overlaps.append(len(set(want) & set(got)) / 5)
        first_hits += got[0] == chunk_id                                                                              # 자기 임베딩이면 자기 청크가 1위
    print(f"\n벡터 상위 5 겹침률 평균 {sum(overlaps) / len(overlaps):.2f}, 자기 청크 1위 {first_hits}/30")
    assert sum(overlaps) / len(overlaps) >= 0.9                                                                       # 근사 검색(양자화)이라 완전 일치는 요구하지 않음
    assert first_hits >= 28


# ==============================================================
# 고정 관계 탐색 하나를 묶음 Cypher(select_graph_bundle)로 실행해 경로 행 목록을 돌려준다 (도착 결정 원문은 읽지 않는다)
# ==============================================================
def traverse(graph, name: str, **values) -> list[dict]:
    parameters = {"traversals": [name], "limit": 100000, "entries": [], "rule_entries": [], "locators": [], "codes": [],
                  "decision_sources": [], "rule_sources": [], "code_sources": [], "have_entries": [], "artifact_ids": [],
                  "max_graph_cases": 0} | values
    parameters["allowed_ids"] = sorted({source for key in ("decision_sources", "rule_sources", "code_sources") for source in parameters[key]})
    traces, _ = graph.graph_bundle(parameters)
    return next((item["paths"] for item in traces if item["name"] == name), [])


# ==============================================================
# 고정 관계 탐색: 같은 HS6 결정·HS 계층 결정·재변경 후속 연결·같은 규정 인용을 Oracle 원본으로 독립 확인
# ==============================================================
@needs_db
def test_traversals_match_oracle(graph, cursor):
    policy = graph.load_policy()
    decision_sources = policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)
    rule_sources = policy.allowed(RULE_DOC, RAG_PATH, GRAPH_PATH)
    code_sources = policy.allowed(HS_CODE, RAG_PATH, GRAPH_PATH)
    assert decision_sources and rule_sources and code_sources

    # same_hs6: 연번에서 시작해 같은 HS6 로 결정된 다른 결정의 연번 집합
    items = rows(cursor, f"SELECT D.NOTICE_ENTRY_NO, I.HS6_CD FROM {S}TCA_CLSF_DCSN_ITEM I JOIN {S}TCA_CLSF_DCSN D "
                         f"ON D.CLSF_DCSN_ID = I.CLSF_DCSN_ID WHERE I.CD_ROLE_CD = 'DECIDED' AND I.HS6_CD IS NOT NULL")
    by_entry: dict[int, set] = {}
    by_hs6: dict[str, set] = {}
    for entry, hs6 in items:
        by_entry.setdefault(int(entry), set()).add(hs6)
        by_hs6.setdefault(hs6, set()).add(int(entry))

    for entry in sample(sorted(by_entry), 60):
        want = {other for hs6 in by_entry[entry] for other in by_hs6[hs6]} - {entry}
        got = {row["entry_no"] for row in traverse(graph, "same_hs6", entries=[entry], decision_sources=decision_sources)}
        assert got == want, entry

    # hs_hierarchy: HS 코드 하위에서 결정된 사례(결정 코드가 현행 HSK 에 있는 것)의 연번 집합
    for code in ("8473", "3304", "330499", "9026", "0101"):
        want = {int(row[0]) for row in rows(cursor, f"SELECT D.NOTICE_ENTRY_NO FROM {S}TCA_CLSF_DCSN_ITEM I JOIN {S}TCA_CLSF_DCSN D "
                                                    f"ON D.CLSF_DCSN_ID = I.CLSF_DCSN_ID WHERE I.HS_EDITION_ID = :e AND I.CD_ROLE_CD = 'DECIDED' "
                                                    f"AND I.CURRENT_MATCH_CD = 'EXACT' AND I.HS_CD LIKE :p", e=HSK, p=code + "%")}
        got = {row["entry_no"] for row in traverse(graph, "hs_hierarchy", codes=[code], decision_sources=decision_sources, code_sources=code_sources)}
        assert got == want, code

    # reclassification: 원천에 기록된 후속 연결(TCA_REPLACED_BY)이 Oracle 의 후속 연번 값과 같다
    successors = rows(cursor, f"SELECT NOTICE_ENTRY_NO, SUCCESSOR_ENTRY_RAW FROM {S}TCA_CLSF_DCSN WHERE SUCCESSOR_ENTRY_RAW IS NOT NULL")
    replaced = {(int(row["start_entry"]), row["entry_no"]) for entry, _ in successors
                for row in traverse(graph, "reclassification", entries=[int(entry)], decision_sources=decision_sources)
                if row["via"] == "TCA_REPLACED_BY"}
    want_replaced = {(int(entry), int(str(raw).strip())) for entry, raw in successors if str(raw).strip().isdigit()}
    assert want_replaced and want_replaced <= replaced                                                                # 후속 연번이 숫자인 연결은 모두 찾는다

    # same_rule: 반환된 결정의 원문에 그 규정 표기가 실제로 있다
    for locator in ("해석에 관한 통칙 제1호", "해석에 관한 통칙 제3호"):
        found = traverse(graph, "same_rule", locators=[locator], rule_sources=rule_sources, decision_sources=decision_sources)
        assert found, locator
        number = locator.rsplit("제", 1)[1].rstrip("호")

        for row in found[:15]:
            body = rows(cursor, f"SELECT DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1) "
                                f"FROM {S}TCA_CLSF_DCSN_EVD E JOIN {S}TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO "
                                f"JOIN {S}TCA_DOC X ON X.DOC_ID = E.DOC_ID WHERE E.CLSF_DCSN_ID = :d AND E.EVD_ROLE = 'DECISION_TEXT'",
                        d=row["decision_id"])[0][0]
            squeezed = "".join(body.split())
            assert "통칙" in squeezed and number in squeezed, (locator, row["decision_id"])


# ==============================================================
# 국가·기간 안내: 한국 정상, 미국·대만 정책 제한, 영국 자료 미확보, 그 밖의 국가 지원 대상 아님, 2027 기간 밖
# ==============================================================
@needs_db
def test_country_and_period_guidance(graph, cursor):
    usage = {row[0]: row[1] for row in rows(
        cursor, f"SELECT DISTINCT T.TERRITORY_CD, U.DATA_USAGE_CD FROM {S}TCA_DATA_USAGE U JOIN {S}TCA_TARIFF_ENTRY E "
                f"ON E.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID JOIN {S}TCA_TERRITORY T ON T.TERRITORY_ID = E.IMPORT_CUSTOMS_TERRITORY_ID "
                f"AND T.TERRITORY_KIND_CD = E.IMPORT_CUSTOMS_TERRITORY_KIND_CD WHERE U.DATA_KIND_CD = 'TARIFF_RATE' "
                f"AND U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM {S}TCA_DATA_USAGE V WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID "
                f"AND V.DATA_KIND_CD = U.DATA_KIND_CD)")}
    assert usage["USA"] == usage["TWN"] == "NOT_USE" and usage["KOR"] == "CONDITIONAL" and "GBR" not in usage        # 정책 기준을 Oracle 에서 독립 확인
    search = TradeSearchService(OpenAI(max_retries=0, timeout=60.0), graph)                                           # 관세 조회만 하며 모델을 호출하지 않는다
    analysis = QuestionAnalysis(hs_codes=["330499"], importers=["KOR", "USA", "TWN"], topics=["tariff"])

    restricted = search.restrictions(["KOR", "USA", "TWN"], AS_OF)
    assert set(restricted) == {"USA", "TWN"} and all(item["reason"] == "NOT_USE" for item in restricted.values())     # 정책 제한
    assert all("조회 결과가 없는 것이 아니라" in item["message"] for item in restricted.values())                      # 자료 없음과 다름을 명시
    documents, gaps = search.tariffs(analysis, [], AS_OF, restricted)
    assert [doc["id"] for doc in documents] == ["TARIFF:KOR:330499"] and gaps == []                                   # 한국만 조회된다

    unsupported = QuestionAnalysis(hs_codes=["330499"], importers=["KOR"], unsupported_countries=["영국", "독일"], topics=["tariff"])
    _, gaps = search.tariffs(unsupported, [], AS_OF, {})
    assert any("영국" in gap and "자료를 확보하지 못" in gap and "관세가 없다는 뜻이 아닙니다" in gap for gap in gaps)       # 영국: 자료 미확보
    assert any("독일" in gap and "지원 대상 국가가 아니" in gap for gap in gaps)                                          # 독일: 지원 대상 아님

    future = search.restrictions(["KOR"], "20270101")
    assert future["KOR"]["reason"] == "NOT_SECURED" and "조회 기간 밖" in future["KOR"]["message"]                       # 2027 은 기간 밖
    documents, _ = search.tariffs(QuestionAnalysis(hs_codes=["330499"], importers=["KOR"], topics=["tariff"]), [], "20270101", future)
    assert documents == []                                                                                            # 2027 세율은 전혀 내지 않는다
