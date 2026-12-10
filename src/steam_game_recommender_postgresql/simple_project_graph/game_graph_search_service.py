"""게임 그래프 검색 Service: BM25·벡터·개념 검색, Multi-hop, 개념 근거.

GameSearchService 를 상속해 임베딩·재순위화·재검색은 그대로 쓰고, 후보를 찾는 방법을 바꿉니다.

    hybrid    BM25 + 벡터 + 개념(질문과 가까운 개념 → 게임) → RRF
    multihop  hybrid 에 더해, 질문에 이름이 나온 게임 → 공유 개념 → 다른 게임 (연결이 없으면 hybrid)
"""

import logging                                                                                  # 대체 사유 기록
import re                                                                                       # 질문에서 게임 이름 찾기

from langfuse import get_client                                                                 # 대체 사유를 Trace 에 기록
from openai import OpenAI                                                                       # 임베딩·재순위화 API client

from .config import (GRAPH_CANDIDATE_K, GRAPH_CONCEPT_EVIDENCE_PER_GAME, GRAPH_CONCEPT_TOP_K,
                     GRAPH_EVIDENCE_TEXT_MAX_CHARS, MULTIHOP_LIMIT, SEARCH_TOP_K, SEED_LIMIT)   # 그래프 검색 상수
from .game_search_service import GameSearchService, extract_keywords, rrf_fusion, search_bm25   # 부모 클래스와 점수 계산
from .tracing import traced                                                                     # Observation 기록

logger = logging.getLogger(__name__)                                                            # 검색 로그

PARTICLES = "와과의은는이가을를에도랑처같보하류만"                                                              # 한글 게임명 바로 뒤에 올 수 있는 조사·어미의 첫 글자


# ==============================================================
# 질문에 이름이 나온 게임 찾기 (LLM 없이 실제 게임명과 대조)
# 입력: 질문, [{id, name, kor_name}] / 반환: 질문에 나온 순서의 [{id, name}] (최대 SEED_LIMIT개)
# 긴 이름부터 찾고 찾은 자리를 지워 "Portal 2" 안의 "Portal" 을 따로 세지 않는다.
# 이름 앞에 글자가 붙어 있으면 다른 단어로 본다 ("일러스트" 안의 "러스트").
# ==============================================================
def match_game_names(question: str, games: list[dict]) -> list[dict]:

    def clean(text: str) -> str:
        return re.sub(r"[™®©]", "", text or "").replace("’", "'").lower().strip()               # 상표 기호·따옴표·대소문자 차이를 없앰

    aliases = []                                                                                # (이름 표기, 게임)

    for game in games:

        for value in (game["name"], game["kor_name"]):
            aliases += [(clean(part), game) for part in (value or "").split(" / ") if clean(part)]
    aliases.sort(key=lambda item: (-len(item[0]), item[1]["id"]))                               # 긴 이름 우선
    text, found = clean(question), {}                                                           # 남은 질문, 게임 ID -> (위치, 게임)

    for alias, game in aliases:

        for match in re.finditer(re.escape(alias), text):
            before = text[match.start() - 1:match.start()]
            after = text[match.end():match.end() + 1]

            if before.isalnum() or (after.isascii() and after.isalnum()):
                continue

            if "가" <= alias[-1] <= "힣" and "가" <= after <= "힣" and after not in PARTICLES:
                continue                                                                        # "리포트" 안의 "리포"
            found.setdefault(game["id"], (match.start(), game))
            text = text[:match.start()] + " " * len(alias) + text[match.end():]                 # 같은 자리를 다시 세지 않음
    ordered = sorted(found.values(), key=lambda item: item[0])[:SEED_LIMIT]
    return [{"id": game["id"], "name": game["name"]} for _, game in ordered]


# 줄바꿈·연속 공백을 정리하고 상한을 넘으면 잘라 "…" 를 붙인다
def shorten_text(text: str, max_chars: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= max_chars else text[:max_chars].rstrip() + "…"


class GameGraphSearchService(GameSearchService):
    MAIN_KEY = "Graph_Hybrid_RRF"
    RERANK_KEY = "Graph_Hybrid_Rerank"

    # game_ids 가 None 이면 서비스 범위(본문이 있는 전체 게임)이며 처음 검색할 때 조회한다
    def __init__(self, client: OpenAI, repository, game_ids: list[str] | None) -> None:
        super().__init__(client, repository, game_ids)
        self.strategy = "hybrid"                                                                # Supervisor 가 고른 전략을 워크플로가 설정

    @property
    def games(self) -> list[dict]:

        if self.game_ids is None:
            self.game_ids = self.repository.load_service_game_ids()
        return super().games

    # 부모의 search 를 대체: BM25·벡터·개념 검색과 RRF 결합
    def search(self, query: str, vector: list[float]) -> dict[str, list[dict]]:
        games = self.games
        keywords = extract_keywords(query, self.kiwi)
        bm25 = search_bm25(games, keywords, self.kiwi, SEARCH_TOP_K)
        vectors = self.repository.search_by_vector(vector, self.game_ids, SEARCH_TOP_K)
        concepts = self.repository.search_by_concept(vector, self.game_ids, GRAPH_CONCEPT_TOP_K, GRAPH_CANDIDATE_K)
        return {"BM25": bm25, "Vector": vectors, "Graph_Concept": concepts,
                "Graph_Hybrid_RRF": rrf_fusion([bm25, vectors, concepts], SEARCH_TOP_K)}

    # 반환에 실제 실행한 전략(strategy)을 담는다. Multi-hop 에 쓸 기준 게임은 항상 원래 질문에서 찾는다.
    def candidates(self, question: str, search_query: str | None = None, embedding_text: str | None = None) -> dict:
        found = super().candidates(question, search_query, embedding_text)

        if self.strategy != "multihop":
            return found | {"strategy": "hybrid"}
        linked_ranking = self.search_multihop(question, found["vector"])

        if linked_ranking is None:
            return found | {"strategy": "hybrid"}
        found["rankings"]["Graph_Multihop"] = linked_ranking
        return found | {"strategy": "multihop"}

    # 질문 속 기준 게임에서 개념을 거쳐 연결된 게임의 순위. 기준 게임이나 연결이 없으면 None.
    def search_multihop(self, question: str, vector: list[float]) -> list[dict] | None:
        seeds = self.find_seed_games(question)
        linked = (self.repository.search_by_multihop([seed["id"] for seed in seeds], self.game_ids, MULTIHOP_LIMIT)
                  if seeds else [])

        if not linked:
            reason = "no_connected_game" if seeds else "no_seed_game"
            logger.warning("Multi-hop 대체: reason=%s -> hybrid", reason)
            get_client().update_current_span(metadata={"multihop_fallback": reason})
            return None
        # 연결 순위와 "연결 게임 안에서의 질문 유사도" 순위를 합쳐 질문의 추가 조건도 반영한다
        similar = self.repository.search_by_vector(vector, [game["id"] for game in linked], len(linked))
        return rrf_fusion([linked, similar], SEARCH_TOP_K)                                      # 경로(paths)는 첫 목록의 값이 유지된다

    @traced("find_seed_games", as_type="retriever")
    def find_seed_games(self, question: str) -> list[dict]:
        self.games                                                                              # 검색 범위가 정해졌는지 확인
        return match_game_names(question, self.repository.load_game_names(self.game_ids))

    def main_candidates(self, rankings: dict) -> list[dict]:
        return rankings.get("Graph_Multihop") or rankings[self.MAIN_KEY]

    # 최종 게임의 개념 근거 (게임 순위는 바꾸지 않는다)
    def load_evidence(self, vector: list[float], games: list[dict]) -> dict[str, list[dict]]:
        evidence = self.repository.load_evidence(vector, [game["id"] for game in games], GRAPH_CONCEPT_EVIDENCE_PER_GAME)

        for items in evidence.values():

            for item in items:
                item["evidence_text"] = shorten_text(item["evidence_text"], GRAPH_EVIDENCE_TEXT_MAX_CHARS)
        return evidence
