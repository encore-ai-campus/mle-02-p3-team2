"""BM25·Vector 후보와 개념 -> 매핑 -> 게임 관계 탐색(Graph_Concept) 후보를 RRF로 결합하고, 최종 게임의 개념 근거를 붙입니다."""

from kiwipiepy import Kiwi                                                                                                  # 한국어 형태소 분석기 (BM25 질문 단어 추출)

from common.neo4j_db_session import Neo4jDbSession                                                       # Cypher 검색에 쓰는 Neo4j 세션

from .config import GRAPH_CANDIDATE_K, GRAPH_CONCEPT_EVIDENCE_PER_GAME, GRAPH_CONCEPT_TOP_K, GRAPH_EVIDENCE_TEXT_MAX_CHARS  # 개념 검색·근거 상수
from .config import SEARCH_TOP_K                                                                                            # 검색 결과 기본 개수
from .game_repository import load_concept_evidence, search_games_by_concept_vector, search_games_by_vector                  # 개념 -> 게임 탐색, 근거 조회, 벡터 검색
from .game_search_service import extract_keywords, rrf_fusion, search_bm25                                                  # 기존 단어 추출·BM25·RRF 결합 (새 점수 공식 없음)


# ==============================================================
# 질문 벡터로 개념 검색 (Graph_Concept): 개념 전수 비교 후 개념 -> 매핑 -> 게임 관계를 따라 게임 후보를 찾음
# 입력: 세션, 질문 벡터, 게임 ID 목록 / 반환: 가장 가까운 개념의 거리 순 게임 목록 (최대 GRAPH_CANDIDATE_K 건)
# region 점수
# 질문과 가까운 상위 GRAPH_CONCEPT_TOP_K 개 개념에서 관계를 따라 닿은 게임만 후보가 된다.
# 게임 점수는 그 게임에 닿은 개념 중 가장 가까운 개념의 거리 하나이며 동점은 GAME_ID 오름차순이다.
# endregion
# ==============================================================
def search_graph_concept(session: Neo4jDbSession, query_vector: list[float], game_ids: list[str]) -> list[dict]:
    return search_games_by_concept_vector(session, query_vector, game_ids, GRAPH_CONCEPT_TOP_K, GRAPH_CANDIDATE_K)


# ==============================================================
# BM25·Vector·Graph_Concept 후보를 검색하고 세 후보를 RRF로 결합 (Graph_Hybrid_RRF)
# 입력: 세션, 질문, 질문 벡터, 게임 ID 목록, 검색 대상 게임(BM25 재료), Kiwi
# 반환: {"BM25": 게임 목록, "Vector": 게임 목록, "Graph_Concept": 게임 목록, "Graph_Hybrid_RRF": 결합 게임 목록}
# region 결합 방식
# 경로별 원본 순위 목록을 rrf_fusion 에 그대로 넣는다 (경로별 가중치 없음). 같은 게임은 GAME_ID 로 합쳐진다.
# BM25·Vector 는 각각 상위 SEARCH_TOP_K(10)건이고 개념 경로는 최대 GRAPH_CANDIDATE_K(20)건이다. 결과는 SEARCH_TOP_K 건이다.
# 키워드 Cypher 검색은 GraphRAG 최종 결과에 쓰이지 않아 실행하지 않는다.
# endregion
# ==============================================================
def search_graph_hybrid(session: Neo4jDbSession, question: str, query_vector: list[float], game_ids: list[str],
                        games: list[dict], kiwi: Kiwi) -> dict[str, list[dict]]:
    keywords = extract_keywords(question, kiwi)                                                                             # 질문 -> BM25 검색 단어
    bm25_games = search_bm25(games, keywords, kiwi, SEARCH_TOP_K)                                                           # 파이썬 BM25 (Cypher 호출 없음)
    vector_games = search_games_by_vector(session, query_vector, game_ids, SEARCH_TOP_K)                                    # Cypher 벡터 검색
    concept_games = search_graph_concept(session, query_vector, game_ids)                                                   # Cypher 개념 -> 매핑 -> 게임
    return {
        "BM25": bm25_games,
        "Vector": vector_games,
        "Graph_Concept": concept_games,
        "Graph_Hybrid_RRF": rrf_fusion([bm25_games, vector_games, concept_games], SEARCH_TOP_K),
    }


# ==============================================================
# 근거 글을 프롬프트 상한(글자 수)에 맞게 자름
# 입력: 글, 상한 / 반환: 상한 이하의 글 (잘렸으면 끝에 "…")
# ==============================================================
def shorten_text(text: str, max_chars: int) -> str:
    text = " ".join((text or "").split())                                                                                   # 줄바꿈·연속 공백을 한 칸으로
    return text if len(text) <= max_chars else text[:max_chars].rstrip() + "…"


# ==============================================================
# 최종 게임(재순위화 결과)의 개념 근거를 질문과 가까운 순으로 조회 (게임 순위는 바꾸지 않음)
# 입력: 세션, 질문 벡터, 순위가 정해진 게임 목록 / 반환: {게임 ID: [개념 근거 목록]}
# region 근거 개수와 길이
# 최종 게임은 BM25·Vector 에서만 나온 게임도 있으므로 개념 경로 후보와 별도로 최종 게임 ID 로 조회해 근거가 빠지지 않게 한다.
# 게임마다 GRAPH_CONCEPT_EVIDENCE_PER_GAME 건을 질문과 가까운 순으로 고르고, 근거 글 한 건은 GRAPH_EVIDENCE_TEXT_MAX_CHARS 자로 자른다.
# 근거가 없는 게임도 빈 목록으로 포함한다.
# endregion
# ==============================================================
def expand_graph_evidence(session: Neo4jDbSession, query_vector: list[float], games: list[dict]) -> dict[str, list[dict]]:
    game_ids = [game["id"] for game in games]                                                                               # 최종 게임 ID (순서 유지)
    evidence = load_concept_evidence(session, query_vector, game_ids, GRAPH_CONCEPT_EVIDENCE_PER_GAME)                      # {게임 ID: [근거]}
    for items in evidence.values():
        for item in items:
            item["evidence_text"] = shorten_text(item["evidence_text"], GRAPH_EVIDENCE_TEXT_MAX_CHARS)
    return evidence
