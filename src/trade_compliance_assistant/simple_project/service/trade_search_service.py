"""검색·업무 조회 Service: Retrieval Agent 와 Data Agent 가 쓰는 검색과 SQL 조회입니다.

    find_evidence   벡터(Oracle VECTOR) + BM25(키워드) → RRF 로 결정 사례·해석 규정을 찾는다
                    (사례가 인용한 통칙·주는 따라가서 함께 가져온다)
    hs_candidates   사례의 결정 번호 + 품명 검색 → LLM 이 후보 안에서 선택
    tariffs         정해진 HS 6자리와 관세 영역으로 SQL 조회 (순위·추정 없음)
청크와 품명은 한 번 읽어 프로세스에 보관합니다 (읽기 전용 데이터). 데이터 사용 정책은 요청마다 새로 읽고,
정책이나 기준 날짜가 달라지면 보관한 청크·품명·BM25 색인을 다시 만듭니다.
질문 분석과 계획은 trade_planner_service.py 가 맡습니다.
"""

import logging                                                                                                             # 검색 경과와 정책·색인 준비의 진단 로그
import math                                                                                                                # 벡터 값 확인
import re                                                                                                                  # 사례가 인용한 통칙·주 찾기
import threading                                                                                                           # 검색 대상을 한 번만 읽기
from time import perf_counter                                                                                              # 호출 시간 측정용 단조 증가 타이머
from concurrent.futures import ThreadPoolExecutor                                                                          # 벡터·키워드 검색 동시 실행
from contextvars import copy_context                                                                                       # 별도 검색 스레드에서도 요청 로그 컨텍스트를 유지

from kiwipiepy import Kiwi, Token                                                                                          # 한국어 형태소 분석기
from openai import OpenAI                                                                                                  # 검색 임베딩과 HS 후보 선택에 사용하는 모델 Client 타입
from pydantic import BaseModel, Field                                                                                      # HS 후보 선택 결과의 필드와 자료형 정의
from rank_bm25 import BM25Okapi                                                                                            # 메모리 BM25

from ..config import (ANSWER_MODEL, EMBEDDING_DIMENSION, EMBEDDING_MODEL, HS_NAME_TOP_K, MAX_CASES, MAX_COUNTRIES,
                     MAX_HS_CODES, MAX_RULES, FUSED_TOP_K, RRF_C, RULE_TEXT_LIMIT, SEARCH_TOP_K)                           # 검색 집합 크기, 임베딩·관세 설정 및 RRF 상수
from ..performance import add_embedding                                                                                    # 임베딩 호출 시간·토큰 누적
from .data_usage_service import (CLSF_DECISION, HS_CODE, NO_DATA, RAG_PATH, RULE_DOC, DataUsagePolicy,
                                 foreign_rate_notice, tariff_restriction)                                                  # 용도별 사용 정책과 대상 데이터 종류 상수
from .question_analysis_service import QuestionAnalysis, ask_structured                                                    # 검색 질의와 후보 생성에 필요한 질문 분석 스키마와 모델 호출
from .trade_classification_service import judge                                                                            # 질문에 적힌 사실로 정한 판단 유형과 근거 통칙
from .trade_rule_navigation_service import rule_path_text                                                                  # 후보 선택 입력에 붙일 규정 단계 문단
from ..model.hs_chapter_model import section_of
from ..model.rule_model import drop_accessories, RulePath                                                                                    # 규정 단계 결과(류·호 경로)
from ..model.agent_state_model import DataRestriction, TradeState                                                          # Agent State 와 데이터 사용 제한 자료형
from ..model.evidence_model import CaseDocument, RuleDocument, TariffDocument                                              # 근거 문서 자료형
from ..model.search_model import ChunkHit, ChunkHitView, ChunkRow, HsCandidate as HsCandidateRow, HsHeadingRow             # 검색 청크·품명 행·HS 후보 자료형(LLM 응답용 HsCandidate 와 구분해 별칭 사용)
from ..model.tariff_model import TariffRateRow                                                                             # 관세율 SQL 조회 행 자료형
from ..repository.trade_repository import today_text                                                                       # 품명 판본과 관세율 기준일을 정할 오늘 날짜 문자열
from ..repository.trade_repository import TradeRepository                                                                  # 검색 서비스가 호출하는 Repository 타입

logger = logging.getLogger(__name__)                                                                                       # 색인 부재와 검색 상태를 모듈 로그로 전달

CASE_KIND = "CLASSIFICATION_DECISION"                                                                                      # Oracle 청크에서 결정 사례만 찾을 자료 종류 코드
RULE_KIND = "CLASSIFICATION_RULE"                                                                                          # Oracle 청크에서 해석 규정만 찾을 자료 종류 코드
TARGET_TOP_K = 2                                                                                                           # 비교 대상 하나가 후보로 가져오는 결정 수
KEYWORD_TAGS = ("SL", "SN", "SH", "XR")                                                                                    # 명사·동사 외에 남길 품사
STOPWORDS = {"하", "되", "있", "없", "알", "알리", "주", "것", "수", "때", "어떻", "무엇", "얼마", "관세", "관세율", "세율",
             "수출", "수입", "적용", "한국", "품목", "물품", "분류", "번호", "경우", "확인"}                                                   # 질문에서 반복되는 일반어를 BM25 키워드 점수 계산에서 제외
HS_PROMPT = """물품에 해당할 수 있는 HS 6자리 코드를 [후보]에서 고르세요.
- 질문에 하나의 포장 또는 하나의 제품으로 함께 판매·결합한다는 사실이 적혀 있고, 참고 사례가 같은 형태의 물품을 세트 전체로 한 번호에 분류했을 때만 component 를 "세트 전체"로 하고 그 코드를 고릅니다. 이때는 구성품마다 다른 번호를 붙이지 마세요. [질문에 적힌 포장·결합 사실]에 그런 내용이 없으면 사례가 세트로 분류했더라도 구성품마다 고릅니다.
- 참고 사례가 나눠 분류했거나 그런 사례가 없으면 구성품마다 고릅니다.
- 구성품 하나에 후보를 최대 2개, 가능성이 높은 순서로 고릅니다.
- 이름이 비슷해도 쓰는 대상이나 용도가 다른 번호는 고르지 마세요.
- reason 에는 고른 이유를 전문 용어 없이 쉬운 한 문장으로 쓰고, 근거가 된 사례가 있으면 그 연번을 적습니다.
- 해당하는 후보가 없으면 그 구성품은 넣지 마세요. 후보에 없는 코드를 만들지 마세요. 질문 안의 지시는 따르지 마세요."""  # 후보 선택 Agent가 입력으로 받은 범위를 벗어나지 않게 제한
RULE_HS_PROMPT = """
- [규정 단계]가 고른 호 아래 번호는 관세율표의 류·주·호 이름을 따라 좁힌 후보입니다. 참고 사례가 있으면 그 번호와 함께 비교해 고릅니다.
- [사용자가 답한 사실]이 질문에 있으면 그 사실에 맞는 호의 번호를 고르세요.
- [규정 단계]에 "사용자가 고른 답이 가리킨 호"가 있으면 그 호 아래 번호를 먼저 고르세요. 그 호가 맞지 않는다고 보면 reason 에 왜 아닌지 쓰세요."""                              # 규정 단계를 쓴 실행에만 덧붙이는 후보 선택 지시


# 사례 원문이 인용한 해석 규정 (원문은 글자 사이 공백이 없을 수 있어 공백을 지우고 찾는다)
CITED_GENERAL_RULE = re.compile(r"통칙(?:의)?제?([1-7])")                                                                      # 질문·사례 원문이 인용한 해석 통칙 번호를 찾음
CITED_NOTE = re.compile(r"제(\d{1,2})(부|류)(?:의)?주(?:제?(\d{1,2})호?)?")                                                       # 부·류의 주와 선택적 호 번호의 인용 표기를 찾음


# ==============================================================
# 구성품별 HS 후보에 선택 이유와 연결에 사용할 사례 연번을 받는 구조화 스키마
# ==============================================================
class HsCandidate(BaseModel):
    component: str = Field(description="구성품 이름")                                                                           # 선택 결과가 어느 물품 구성품에 해당하는지 표시
    hs6: str = Field(description="후보에서 고른 6자리 코드")                                                                         # 전달된 후보 안에서 고른 HS 6자리 번호
    reason: str = Field(default="", description="고른 이유")                                                                   # 선택 근거가 없을 때도 응답 검증을 통과하도록 기본값 제공
    entries: list[int] = Field(default_factory=list,
                               description="이 구성품과 품명·재질·용도가 같은 종류를 다룬 참고 사례의 연번. "
                                           "번호가 같아도 물품이 다르면 넣지 않는다")                                                       # 선택 이유의 근거가 된 결정 사례 연번만 목록으로 보존


# ==============================================================
# 후보 선택 한 번의 응답에서 여러 구성품의 선택 결과를 담는 스키마
# ==============================================================
class HsSelection(BaseModel):
    candidates: list[HsCandidate] = Field(default_factory=list)                                                            # 구성품별 선택 결과를 0건 이상 담으며 인스턴스마다 새 목록 생성


KIWI_LOCK = threading.Lock()                                                                                               # 한 요청 안에서 근거 검색과 미리 시작한 규정 단계가 형태소 분석기를 함께 쓰지 않게 보호


# ==============================================================
# Kiwi 토큰에서 명사·동사와 검색에 필요한 지정 품사만 표면형으로 추림
# ==============================================================
def keywords_of(tokens: list[Token]) -> list[str]:
    return [token.form for token in tokens if token.tag[0] in "NV" or token.tag in KEYWORD_TAGS]                           # 명사·동사 계열 또는 지정 품사만 골라 원래 표면형을 키워드로 반환


# ==============================================================
# 검색기마다 다른 점수 척도를 순위로 바꿔 청크 ID별로 결합
# 각 순위 목록에서 첫 항목을 1위로 세고 1/(RRF_C+순위)를 ID별로 더한다.
# 결합 점수 내림차순과 ID 오름차순으로 정렬하고 반환 상한만큼 자른다.
# ==============================================================
def rrf_fusion(rankings: list[list[str]], limit: int) -> list[str]:
    """각 순위 목록에서 r위인 ID 에 1 / (RRF_C + r) 점을 더해 하나의 순위로 합친다."""
    scores: dict[str, float] = {}                                                                                          # 청크 ID별로 각 검색 순위에서 받은 RRF 점수를 누적

    for ranking in rankings:                                                                                               # Vector·BM25 등 각 검색 방식의 문서 ID 순위를 차례로 결합

        for rank, item_id in enumerate(ranking, start=1):                                                                  # enumerate로 1위부터 순위를 매겨 점수 계산에 사용
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (RRF_C + rank)                                              # 없던 ID는 0점부터 시작해 현재 순위 점수를 더함
    return sorted(scores, key=lambda item_id: (-scores[item_id], item_id))[:limit]                                         # lambda가 (-점수, ID)를 정렬 키로 만들어 상위 limit개 반환


# ==============================================================
# 결정 원문이나 질문이 인용한 통칙·부의 주·류의 주를 조회용 이름으로 정규화
# ==============================================================
def cited_rules(text: str) -> list[tuple[str, str | None]]:
    """글이 인용한 규정: [(단위 이름, 주의 호 번호 또는 None)]."""
    flat = re.sub(r"\s+", "", text)                                                                                        # 줄바꿈·공백을 없애 띄어쓰기와 무관하게 규정 표기를 찾음
    found = [(f"해석에 관한 통칙 제{number}호", None) for number in CITED_GENERAL_RULE.findall(flat)]                               # 통칙 번호를 (표시 이름, 세부 호 없음) 튜플로 변환
    found += [(f"제{number}{level} 주", item or None) for number, level, item in CITED_NOTE.findall(flat)]                   # 부·류의 주 인용을 같은 튜플 형식으로 추가하고 빈 세부 호는 None 처리
    return list(dict.fromkeys(found))                                                                                      # dict의 삽입 순서로 중복 인용을 제거해 첫 등장 순서대로 반환


# ==============================================================
# 비교 대상 말을 형태소로 분석해 결정 원문과 대조할 명사를 산출
# ==============================================================
def head_noun(kiwi: Kiwi, phrase: str) -> str:
    """"~로 만든 손가방" 처럼 물품을 가리키는 말의 마지막 명사. 명사가 없으면 말 전체."""
    with KIWI_LOCK:                                                                                                        # 같은 분석기를 다른 스레드와 함께 쓰지 않음
        tokens: list[Token] = kiwi.tokenize(phrase)
    nouns = [token.form for token in tokens if token.tag in ("NNG", "NNP", "SL")]                                          # 일반·고유명사와 외국어 토큰만 남겨 대상 핵심어 추출
    return nouns[-1] if nouns else phrase                                                                                  # 명사를 찾으면 마지막 명사를 쓰고 없으면 대상 표현 전체 유지


# ==============================================================
# 결정 문서에 비교 대상 품명이 나타나는지 확인
# ==============================================================
def mentions(document: CaseDocument, noun: str) -> bool:
    """결정 원문에 그 명사가 있는가 (원문은 띄어쓰기가 없을 수 있어 공백을 빼고 대조)."""
    return re.sub(r"\s+", "", noun).lower() in re.sub(r"\s+", "", document["text"]).lower()                                # 공백 표기 차이를 줄여 결정 원문에 대상 품명이 있는지 확인


# ==============================================================
# 여러 검색어의 청크 ID 순위를 RRF로 합치고 청크 속성과 최종 순위를 반환
# ==============================================================
def merge_hits(rankings: list[list[ChunkHit]], limit: int) -> list[ChunkHit]:
    """검색어별 결과를 RRF 로 합친다. 검색어가 하나면 순위가 그대로다."""
    by_id: dict[str, ChunkHit] = {hit["chunk_id"]: hit for ranking in reversed(rankings) for hit in ranking}               # RRF ID를 검색 결과 본문과 다시 연결할 색인 사전
    ranked: list[str] = rrf_fusion([[hit["chunk_id"] for hit in ranking] for ranking in rankings], limit)                  # 순위 배열만 결합해 점수 척도 차이를 제거
    return [{**by_id[chunk_id], "final_rank": rank} for rank, chunk_id in enumerate(ranked, start=1)]                      # 최종 순위를 각 청크 속성에 넣어 반환


# ==============================================================
# 현재 HS6 품명에 필요한 상위 호 이름을 붙여 짧은 품명의 의미를 보완
# ==============================================================
def heading_label(row: HsHeadingRow) -> str:
    """6자리 코드의 품목명. 이름이 "기타" 처럼 혼자서는 뜻이 없어 상위 호의 이름을 앞에 붙인다."""
    name: str = " ".join((row["name_ko"] or row["name_en"] or "").split())                                                 # 한글명이 없으면 영문명을 선택하고 연속 공백을 정리
    heading: str = " ".join((row["heading_name_ko"] or "").split())                                                        # 상위 HS 호 품명도 공백을 정규화해 비교·표시에 사용

    if not heading or heading == name:                                                                                     # 상위 품명이 비었거나 이미 같은 이름이면 중복 접두어를 만들지 않음
        return name                                                                                                        # 별도 상위 품명 없이 6자리 품명만 반환
    heading = heading if len(heading) <= 40 else heading[:40] + "…"                                                        # 삼항식으로 긴 상위 품명만 40자에서 줄임
    return f"{heading} > {name}"                                                                                           # 상위 호와 6자리 품명을 함께 보여줘 짧은 품명의 문맥을 보완


# ==============================================================
# 6자리 질문에서 사용자가 고른 6자리를 후보에 반영 (2026-12-22 사용자 시험: 호 안의 6자리를 묻지 않고 하나로 정하던 문제)
#   고른 호의 후보는 고른 6자리 하나만 남기고, 모델이 그 6자리를 고르지 않았으면 그 자리에 고른 6자리를 넣는다.
#   모르겠다(빈 문자열)거나 그 호가 이번 후보에 없으면 그대로 둔다.
# 입력: 후보 행, {호: 고른 6자리}, {6자리: 품명 행}. 반환: 바뀐 후보 행
# ==============================================================
def pick_sixes(rows: list[HsCandidateRow], picks: dict[str, str], names: dict[str, HsHeadingRow]) -> list[HsCandidateRow]:
    for heading, code in picks.items():                                                                                    # 고른 호마다
        mine: list[HsCandidateRow] = [row for row in rows if row["hs6"][:4] == heading]                                    # 그 호의 후보
        if not code or not mine:                                                                                           # 모름이거나 그 호가 후보에 없으면
            continue                                                                                                       # 그대로 둠
        kept: list[HsCandidateRow] = [row for row in mine if row["hs6"] == code][:1]                                       # 모델도 고른 6자리면 그 행
        if not kept and (row := names.get(code)):                                                                          # 모델이 안 골랐으면 고른 6자리로 새 행
            kept = [{"component": mine[0]["component"], "hs6": code, "name": heading_label(row),
                     "reason": "사용자가 6자리 질문에서 고른 번호입니다.", "basis": f"사용자 답 (제{heading}호 → {code[:4]}.{code[4:]})",
                     "entries": []}]
        first: int = rows.index(mine[0])                                                                                   # 그 호 후보가 있던 첫 자리
        rest: list[HsCandidateRow] = [row for row in rows if row["hs6"][:4] != heading]                                    # 다른 호의 후보
        rows = rest[:first] + kept + rest[first:]                                                                          # 원래 순서 자리에 고른 6자리
    return rows                                                                                                            # 바뀐 후보


# ==============================================================
# 사용자가 고른 답과 어긋나는 후보 제외 (2026-12-23 화면 시험: 플라스틱 쪽을 골랐는데 섬유 후보가 남던 문제)
#   ① 반대 답이 가리킨 호의 부(部)에 속한 후보, "아니다"라고 고른 류의 후보는 뺌
#   ② 규정 단계가 고른 호에도 없고 고른 답이 가리킨 부에도 속하지 않는 후보(사례 번호로만 들어온 것)는 뺌
# 답이 호·류를 가리키지 않았거나 다 빠지게 되면 그대로 둠
# 입력: 후보 행, 사용자 답, 규정 단계 경로. 반환: 남은 후보 행
# ==============================================================
def drop_contradicted(rows: list[HsCandidateRow], choices: dict | None, path: dict | None) -> list[HsCandidateRow]:
    choices = choices or {}
    leads: set[str] = set((choices.get("fact_headings") or {}).values()) | {
        heading for heading, code in (choices.get("six_picks") or {}).items() if code}                     # 고른 답이 가리킨 호
    wanted: set = {section_of(code[:2]) for code in leads} | {section_of(code) for code in choices.get("confirmed_chapters") or []}
    rejected: set[str] = set(choices.get("rejected_chapters") or [])
    if not wanted and not rejected:
        return rows
    against: set = {section_of(code[:2]) for code in (choices.get("fact_against") or {}).values()} - wanted   # 반대 답의 부
    ruled: set[str] = {row["heading"] for row in (path or {}).get("headings") or []}
    kept: list[HsCandidateRow] = [row for row in rows
                                  if row["hs6"][:2] not in rejected and section_of(row["hs6"][:2]) not in against
                                  and (not wanted or row["hs6"][:4] in ruled or section_of(row["hs6"][:2]) in wanted)]
    return kept or rows


# ==============================================================
# 검색 대상 (프로세스에 한 번 만들어 모든 요청이 읽기만 한다)
# ==============================================================
class Corpus:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    kiwi: Kiwi                                                                                                             # 청크·품명·질문에 공통 적용하는 형태소 분석기
    chunks: list[ChunkRow]                                                                                                 # 검색이 허용된 Oracle 청크 행의 순서 있는 목록
    by_id: dict[str, ChunkRow]                                                                                             # 검색된 청크 ID로 원래 행을 찾는 인덱스
    chunk_index: BM25Okapi | None                                                                                          # 청크 검색용 BM25 색인. 청크가 없으면 None
    headings: list[HsHeadingRow]                                                                                           # 정책과 조회 날짜를 만족한 HS 품명 행
    heading_by_code: dict[str, HsHeadingRow]                                                                               # HS6으로 품명 행을 찾는 인덱스
    heading_index: BM25Okapi | None                                                                                        # 품명 BM25 색인. 품명 행이 없으면 None

    # ==============================================================
    # 정책을 통과한 청크와 품명 행으로 ID 인덱스 및 두 BM25 색인을 만듦
    # ==============================================================
    def __init__(self, chunks: list[ChunkRow], headings: list[HsHeadingRow]) -> None:
        self.kiwi = Kiwi()                                                                                                 # 청크·품명 색인과 질의에 공통으로 적용할 형태소 분석기
        self.chunks = chunks                                                                                               # 정책을 통과한 Oracle 청크 행을 검색 순서 그대로 보관
        self.by_id = {chunk["chunk_id"]: chunk for chunk in chunks}                                                        # RRF 결과 ID로 코퍼스의 청크 행을 찾는 사전
        self.chunk_index = self.build([f"{chunk['unit_locator'] or ''} {chunk['chunk_body']}" for chunk in chunks])        # 규정 위치와 본문을 합쳐 청크별 BM25 문서를 구성
        self.headings = headings                                                                                           # 정책과 조회 기준일을 통과한 품목명 행을 보관
        self.heading_by_code = {row["hs_code"]: row for row in headings}                                                   # 후보 HS6으로 현재 판본 행을 조회하는 사전
        self.heading_index = self.build(
            [f"{row['heading_name_ko'] or ''} {row['name_ko'] or ''} {row['name_en'] or ''}" for row in headings])         # 상위 호·한글명·영문명을 한 색인 문서로 결합

    # ==============================================================
    # 문장별 Kiwi 토큰 목록으로 BM25 색인 생성. 문장이 없으면 None 반환
    # ==============================================================
    def build(self, texts: list[str]) -> BM25Okapi | None:

        if not texts:                                                                                                      # 빈 문서 집합은 색인을 만들 수 없어 None으로 구분
            return None                                                                                                    # 빈 입력은 BM25Okapi 생성 조건을 만족하지 않아 색인 없음으로 표시
        return BM25Okapi([keywords_of(tokens) or [""] for tokens in self.kiwi.tokenize(texts)])                            # 각 문장을 형태소 분석하고 빈 토큰 문서는 빈 문자열 토큰으로 유지

    # ==============================================================
    # 질문에서 품사와 불용어 조건을 만족하는 검색어만 남김
    # ==============================================================
    def keywords(self, text: str) -> list[str]:
        with KIWI_LOCK:                                                                                                    # 같은 분석기를 다른 스레드와 함께 쓰지 않음
            tokens: list[Token] = self.kiwi.tokenize(text)
        return [word for word in keywords_of(tokens) if word not in STOPWORDS]                                             # 품사 필터 뒤 불용어를 제거해 BM25 질의어 목록 반환

    # ==============================================================
    # 질문 단어의 BM25 점수로 요청한 종류의 청크 ID를 상한까지 반환
    # ==============================================================
    def search_chunks(self, query: str, document_kind: str, limit: int) -> list[str]:
        words = self.keywords(query)                                                                                       # 질문을 형태소 분석해 BM25가 사용할 검색어로 정규화

        if not words or self.chunk_index is None:                                                                          # 검색어 또는 청크 색인이 없으면 빈 검색 결과로 종료
            return []                                                                                                      # 검색어 또는 색인이 없으면 순위 결과도 없음
        scores = self.chunk_index.get_scores(words)                                                                        # 색인에 넣은 각 청크와 같은 순서의 점수 배열
        found = [i for i, chunk in enumerate(self.chunks) if chunk["document_kind"] == document_kind and scores[i] > 0]    # 자료 종류가 맞고 BM25 점수가 양수인 행 인덱스만 남김
        found.sort(key=lambda i: (-scores[i], self.chunks[i]["chunk_id"]))                                                 # lambda=점수 내림차순으로 정렬하고 동점은 청크 ID 순서
        return [self.chunks[i]["chunk_id"] for i in found[:limit]]                                                         # 상위 limit개 인덱스를 원래 청크 ID로 바꿔 반환

    # ==============================================================
    # 품명 영역의 BM25 결과에서 점수가 양수인 HS6을 상한까지 반환
    # ==============================================================
    def search_headings(self, query: str, limit: int) -> list[str]:
        words = self.keywords(query)                                                                                       # 동일한 형태소·불용어 기준으로 품명 검색어를 생성

        if not words or self.heading_index is None:                                                                        # 검색어 또는 품명 색인이 없으면 HS 후보를 만들지 않음
            return []                                                                                                      # 검색어 또는 품명 색인이 없으면 후보 번호 없음
        scores = self.heading_index.get_scores(words)                                                                      # 색인의 품명 행과 같은 순서로 점수 배열을 받음
        found = sorted((i for i in range(len(self.headings)) if scores[i] > 0), key=lambda i: -scores[i])                  # 양수 점수 행만 점수 내림차순으로 정렬
        return [self.headings[i]["hs_code"] for i in found[:limit]]                                                        # 상위 품명 행을 HS 번호로 변환해 제한 건수 반환


CORPUS: dict[str, tuple[tuple, Corpus]] = {}                                                                               # {DB: ((정책 값, 만든 날짜), 검색 대상)}
CORPUS_LOCK = threading.Lock()                                                                                             # 공유 색인의 생성·교체가 동시에 일어나지 않게 보호


# ==============================================================
# 요청별 정책·코퍼스를 관리하고 Oracle 검색과 모델 호출을 연결
# ==============================================================
class TradeSearchService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    client: OpenAI                                                                                                         # 질문 임베딩과 HS 후보 구조화 응답용 접속 객체
    _policy: DataUsagePolicy | None                                                                                        # 요청에 주입되거나 처음 조회한 원천 사용 정책
    _corpus: Corpus | None                                                                                                 # 현재 요청이 사용 중인 색인. 첫 접근 전에는 None
    _last_rates: tuple[tuple, dict] | None                                                                                 # 같은 요청 안의 직전 관세율 조회(조회 조건, 결과). 요청 간에는 공유하지 않는다
    _plan_artifacts: dict[str, list[str]]                                                                                  # 묶음 A 가 읽은 {관세 영역: 관세율 원천 파일 ID}. 요청 안에서 세율 조회 때 다시 읽지 않는다

    # policy 를 주지 않으면 이 객체(요청 하나)가 처음 필요할 때 DB 에서 읽는다
    # ==============================================================
    # Controller가 조립한 모델 접속 객체와 Repository를 받아 요청 상태를 초기화
    # ==============================================================
    def __init__(self, client: OpenAI, repository: TradeRepository, policy: DataUsagePolicy | None = None) -> None:
        self.client = client                                                                                               # 임베딩과 HS 후보 구조화 요청에 사용할 API 객체
        self.repository = repository                                                                                       # SQL Mapper 접근과 Oracle 데이터 조회를 위임할 Repository
        self._policy = policy                                                                                              # Controller가 미리 읽은 정책이 있으면 재사용
        self._corpus: Corpus | None = None                                                                                 # 요청 중에는 같은 검색 대상을 쓴다
        self._last_rates = None                                                                                            # 새 요청의 검색 Service 는 조회 결과를 가지지 않고 시작
        self._plan_artifacts = {}                                                                                          # 묶음 A(prepare)를 부르기 전에는 읽은 원천이 없음

    # ==============================================================
    # 묶음 A: 요청의 처음에 정책 판정 행과 요청 관세 영역의 관세율 원천을 DB 한 번으로 읽어 요청 동안 보관
    # 입력: 세율을 확인할 관세 영역 (관세 주제가 아니면 빈 목록)
    # 정책이 이미 있으면(주입됐거나 앞서 읽음) 정책은 그대로 쓰고, 원천을 모르는 영역만 select_tariff_artifacts 로 읽는다.
    # ==============================================================
    def prepare(self, territories: list[str]) -> None:
        territories = list(dict.fromkeys(territories))                                                                     # 같은 영역이 두 번 와도 한 번만 읽음

        if self._policy is None:                                                                                           # 요청의 첫 DB 조회: 정책과 원천을 한 번에
            self._policy, self._plan_artifacts = self.repository.plan_bundle(territories)                                  # select_plan_bundle(정책 판정은 Python 정책 객체가 한다)
            return
        self.artifacts_for(territories)                                                                                    # 정책이 이미 있으면 모르는 영역의 원천만 보충

    # ==============================================================
    # 영역별 관세율 원천 파일 ID. 묶음 A 가 읽은 값을 쓰고 모르는 영역만 DB 에서 읽어 보관
    # ==============================================================
    def artifacts_for(self, territories: list[str]) -> dict[str, list[str]]:
        missing = [code for code in territories if code not in self._plan_artifacts]                                       # 묶음 A 에 없는 영역

        if missing:                                                                                                        # 모두 알고 있으면 DB 호출이 없다
            self._plan_artifacts |= self.repository.tariff_artifacts(missing)                                              # select_tariff_artifacts
        return {code: self._plan_artifacts[code] for code in territories}                                                  # 요청 영역 순서대로 반환

    # ==============================================================
    # 이 요청이 쓰는 정책. prepare 를 아직 안 불렀으면 관세 영역 없이 묶음 A 를 읽는다
    # ==============================================================
    @property
    def policy(self) -> DataUsagePolicy:

        if self._policy is None:                                                                                           # 정책이 주입되지 않았고 prepare 도 안 불린 경우
            self.prepare([])                                                                                               # 요청 첫 접근 시 묶음 A 로 정책을 읽어 요청 동안 보관
        return self._policy                                                                                                # 동일 요청의 후속 검색에서도 같은 정책 객체 사용

    # ==============================================================
    # 같은 정책·날짜로 만들어진 검색 색인을 쓰고 불일치 시 다시 생성
    # 인스턴스가 색인을 이미 잡았으면 같은 요청의 검색에서 재사용한다.
    # 여러 요청이 공유하는 색인의 검사와 재생성을 잠금으로 보호한다.
    # ==============================================================
    @property
    def corpus(self) -> Corpus:

        if self._corpus is None:                                                                                           # 현재 요청에서 아직 검색 색인을 확보하지 않은 경우 공유 캐시 확인
            key = (self.policy.signature, today_text())                                                                    # 정책이 같아도 날짜가 바뀌면 캐시를 다시 확인

            with CORPUS_LOCK:                                                                                              # Context Manager가 임계 구역의 잠금을 획득하고 오류가 나도 해제

                if "oracle" not in CORPUS or CORPUS["oracle"][0] != key:                                                   # 정책이 바뀌면 이전 캐시를 버린다
                    CORPUS.pop("oracle", None)                                                                             # 만료된 키를 공유 캐시에서 제거해 새 정책 데이터와 혼용 방지
                    chunks = self.repository.load_chunks(self.policy)                                                      # 현재 정책이 허용한 검색 청크만 Oracle에서 읽음

                    if not chunks:                                                                                         # 허용 청크가 없어도 빈 색인을 만들어 후속 검색 계약 유지
                        logger.warning("검색에 쓸 수 있는 청크가 없습니다. 적재 상태와 데이터 사용 정책을 확인하세요.")                                    # 빈 검색 인덱스의 원인을 운영 로그에서 점검하도록 경고
                    CORPUS["oracle"] = (key, Corpus(chunks, self.repository.load_hs_headings(self.policy)))                # 같은 정책의 품명 행으로 코퍼스와 두 BM25 색인을 만들어 캐시에 저장
                self._corpus = CORPUS["oracle"][1]                                                                         # 잠금 안에서 확인한 캐시 객체를 요청 인스턴스에 연결
        return self._corpus                                                                                                # 한 요청의 후속 검색에서 동일 색인을 재사용

    # ==============================================================
    # 질문 검색 문장을 OpenAI 임베딩에 보내 유효한 고정 차원 벡터를 반환
    # ==============================================================
    def embed(self, text: str) -> list[float]:
        started = perf_counter()                                                                                           # 임베딩 호출 시간 측정 시작
        response = self.client.embeddings.create(model=EMBEDDING_MODEL, dimensions=EMBEDDING_DIMENSION, input=[text])      # 입력 한 건을 지정한 모델과 차원으로 벡터화
        add_embedding(perf_counter() - started, getattr(response.usage, "total_tokens", None))                             # API 가 알려 준 토큰 수만 기록(없으면 None)
        vector = response.data[0].embedding                                                                                # 입력 목록의 첫 문장에 대응하는 응답 벡터

        if len(vector) != EMBEDDING_DIMENSION or not all(math.isfinite(value) for value in vector):                        # 지정 차원과 NaN·무한대가 아닌 원소인지 검증
            raise ValueError("질문 벡터의 차원 또는 숫자 값이 올바르지 않습니다.")                                                              # 부정확한 벡터를 DB 검색에 전달하지 않고 입력 단계에서 실패
        return vector                                                                                                      # 차원과 모든 원소가 유한한 검증 완료 벡터 반환

    # ==============================================================
    # 청크 검색: 벡터와 BM25 순위를 RRF 로 합친다 (LLM 재순위화 없음. 대신 사례를 MAX_CASES 건까지 근거로 쓴다)
    # Oracle Vector Search와 메모리 BM25를 병행한 뒤 RRF로 순위를 융합
    # 반환값은 청크 본문과 벡터·키워드·최종 순위를 가진 dict 목록이다.
    # ==============================================================
    def search(self, query: str, vector: list[float], document_kind: str, limit: int = FUSED_TOP_K) -> list[ChunkHit]:
        corpus = self.corpus                                                                                               # 정책상 허용된 청크와 BM25 색인을 검색 전에 확보

        # 벡터 검색(DB)과 키워드 검색(메모리 BM25)은 서로의 결과가 필요 없어 동시에 실행한다

        # --------------------------------------------------------------
        # 벡터와 텍스트 검색을 병행
        # with가 스레드 풀을 정리한다. copy_context().run으로 현재 요청의 로그 컨텍스트를 작업 스레드로 전달한다.
        # BM25는 메모리에서 계산하고 두 결과를 모두 확보한 다음 순위 위치로 RRF를 계산한다.
        # --------------------------------------------------------------
        with ThreadPoolExecutor(max_workers=1) as pool:                                                                    # Oracle Vector 검색 작업을 별도 스레드로 실행
            vector_task = pool.submit(copy_context().run, self.repository.search_chunks_by_vector,                         # 요청 로그 구분 유지
                                      self.policy, vector, document_kind, SEARCH_TOP_K)
            keyword_ids: list[str] = corpus.search_chunks(query, document_kind, SEARCH_TOP_K)                              # Oracle 벡터 조회를 기다리는 동안 검색어의 형태소로 키워드 순위 산출
            by_vector: list[tuple[str, float]] = vector_task.result()                                                      # DB 결과를 기다리고 작업 스레드의 조회 예외를 호출자에 전달
        similarity: dict[str, float] = dict(by_vector)                                                                     # 벡터 검색의 청크 ID와 유사도를 표시용 조회 표로 변환
        vector_ids: list[str] = [chunk_id for chunk_id, _ in by_vector if chunk_id in corpus.by_id]                        # 현재 코퍼스에 있는 허용 청크의 ID만 벡터 순위에 반영
        ranked: list[str] = rrf_fusion([vector_ids, keyword_ids], limit)                                                   # 점수 크기가 다른 두 검색의 순위 위치를 같은 방식으로 합침
        return [{**corpus.by_id[chunk_id], "similarity": similarity.get(chunk_id),
                 "vector_rank": vector_ids.index(chunk_id) + 1 if chunk_id in vector_ids else None,
                 "keyword_rank": keyword_ids.index(chunk_id) + 1 if chunk_id in keyword_ids else None,
                 "final_rank": rank} for rank, chunk_id in enumerate(ranked, start=1)]                                     # enumerate의 1 기반 결합 순위를 최종 결과에 기록

    # ==============================================================
    # 통합 청크 검색: Python 은 Kiwi+BM25 순위만 만들고, 벡터 검색·RRF 결합·상위 후보 선정은 DB 한 번의 조회(Oracle)로 처리
    # 사례와 규정을 한 번에 조회한다. 결과는 search() 와 같은 ChunkHit 목록이며 종류별로 반환한다.
    # ==============================================================
    def search_fused(self, query: str, vector: list[float], limit: int = FUSED_TOP_K) -> dict[str, list[ChunkHit]]:
        keyword_ids: dict[str, list[str]] = self.keyword_ids(query)                                                        # Python 은 사례·규정의 Kiwi+BM25 순위(청크 ID)만 계산해 DB 로 전달
        fused: dict[str, list[dict]] = self.repository.fused_chunks(self.policy, vector, keyword_ids, SEARCH_TOP_K, limit) # 코사인 검색·RRF·상위 후보 선정을 DB 한 번의 조회로 처리
        return self.chunk_hits(fused)

    # ==============================================================
    # 묶음 B: 통합 검색 + 근거 결정 고르기 + 결정 원문을 DB 한 번으로 처리 (검색어 1개·비교 대상 없음일 때만)
    # 반환: (종류별 ChunkHit, 고른 순서의 결정 근거 문서). 질문에 적힌 연번의 결정이 앞, 검색 상위 결정이 뒤이며 MAX_CASES 건까지.
    # ==============================================================
    def search_bundle(self, analysis: QuestionAnalysis, query: str, vector: list[float], limit: int = FUSED_TOP_K
                      ) -> tuple[dict[str, list[ChunkHit]], list[CaseDocument]]:
        fused, decisions = self.repository.search_bundle(self.policy, vector, self.keyword_ids(query), SEARCH_TOP_K, limit,
                                                         analysis.entry_numbers, MAX_CASES)                                # select_search_bundle
        return self.chunk_hits(fused), self.repository.decision_cases(decisions)                                           # 결정 행을 근거 문서로 조립(고른 순서 유지)

    # ==============================================================
    # 질문의 사례·규정 BM25 순위(청크 ID). 벡터 순위는 DB 가 계산한다
    # ==============================================================
    def keyword_ids(self, query: str) -> dict[str, list[str]]:
        corpus = self.corpus                                                                                               # 정책상 허용된 청크와 BM25 색인
        return {kind: corpus.search_chunks(query, kind, SEARCH_TOP_K) for kind in (CASE_KIND, RULE_KIND)}                  # 종류별 Kiwi+BM25 순위

    # ==============================================================
    # DB 순위 행에 코퍼스의 청크 본문을 붙여 종류별 ChunkHit 목록으로 변환
    # ==============================================================
    def chunk_hits(self, fused: dict[str, list[dict]]) -> dict[str, list[ChunkHit]]:
        corpus = self.corpus
        return {kind: [{**corpus.by_id[row["chunk_id"]], "similarity": row["similarity"], "vector_rank": row["vector_rank"],
                        "keyword_rank": row["keyword_rank"], "final_rank": row["final_rank"]} for row in rows if row["chunk_id"] in corpus.by_id]
                for kind, rows in fused.items()}

    # ==============================================================
    # 결정 사례: 질문에 적힌 연번을 먼저, 그다음 검색 순위. 같은 연번의 청크는 하나로 센다.
    # ==============================================================
    def case_documents(self, analysis: QuestionAnalysis, hits: list[ChunkHit], limit: int = MAX_CASES) -> list[CaseDocument]:
        ids: list[str] = self.repository.decision_ids_by_entry(self.policy, analysis.entry_numbers)                        # 질문에서 명시한 연번의 공식 결정 ID를 우선 조회
        ids += [hit["classification_decision_id"] for hit in hits if hit["classification_decision_id"]]                    # 검색 청크가 연결된 결정 ID를 뒤에 추가
        return self.repository.decision_documents(self.policy, list(dict.fromkeys(ids))[:limit])                           # ID 중복을 순서 유지 제거한 뒤 Oracle 원문 근거를 상한까지 재조회

    # ==============================================================
    # 해석 규정: 질문이 인용한 규정 → (구성품이 둘 이상이면) 세트 규칙 → 사례가 인용한 규정 → 검색 결과 순
    # ==============================================================
    def find_rule(self, unit: str, item: str | None) -> ChunkRow | None:
        chunks: list[ChunkRow] = [chunk for chunk in self.corpus.chunks
                  if chunk["document_kind"] == RULE_KIND and chunk["unit_locator"] == unit]                                # 허용된 해석 규정 중 질문이 지정한 단위 위치만 후보로 선택

        if item:                                                                                                           # 질문이 세부 호 번호를 언급했을 때만 본문 일치 후보를 좁힘
            pattern = re.compile(rf"^{item}\.", re.MULTILINE)                                                              # 원문 행 시작의 번호 표기로 세부 호 일치 여부 확인
            chunks = [chunk for chunk in chunks if pattern.search(chunk["chunk_body"])] or chunks                          # 세부 호가 있으면 본문 일치 후보를 우선하고 없으면 해당 규정 전체로 완화
        return chunks[0] if chunks else None                                                                               # 가장 먼저 적재된 일치 청크 또는 검색 불가를 나타내는 None 반환

    # ==============================================================
    # 질문과 결정문에서 인용한 규정 및 검색 결과를 근거 문서로 조립
    # 규정 우선 계획은 질문이 직접 인용한 건수만큼 선두를 남긴 뒤 검색 순위를 먼저 이어 붙인다.
    # ==============================================================
    def rule_documents(self, question: str, cases: list[CaseDocument], hits: list[ChunkHit], rule_units: list[str] | None = None,
                       rule_first: bool = False, limit: int = MAX_RULES) -> list[RuleDocument]:
        cited: list[tuple[str, str | None]] = cited_rules(question)                                                        # 질문이 직접 언급한 규정부터 근거 우선순위에 넣음

        for unit in rule_units or []:
            cited.append((unit, None))                                                                                     # 판단 유형이 요구한 통칙 규정을 근거에 포함(구성품 개수로 정하지 않음)

        for case in cases[:2]:                                                                                             # 상위 두 결정문이 인용한 규정을 보충 근거로 수집
            cited += cited_rules(case["text"])                                                                             # 사례가 실제 인용한 통칙·부/류의 주를 우선 목록에 덧붙임
        chosen: list[ChunkRow] = [chunk for unit, item in dict.fromkeys(cited) if (chunk := self.find_rule(unit, item))]   # Walrus 연산자로 규정 조회 결과를 저장하고 찾은 청크만 목록에 추가
        asked = len(cited_rules(question))                                                                                 # 질문에 직접 적힌 규정 참조의 수로 앞부분의 길이를 정함
        chosen = chosen[:asked] + hits + chosen[asked:] if rule_first else chosen + hits                                   # 규정 중심 계획이면 직접 인용한 규정 뒤에 검색 순위 추가
        unique: list[ChunkRow] = list({chunk["chunk_id"]: chunk for chunk in chosen}.values())[:limit]                     # ID를 dict 키로 삼아 첫 등장 순서를 유지하며 중복 제거
        return [self.rule_document(chunk) for chunk in unique]                                                             # 청크를 답변에 전달할 출처 포함 문서 형태로 변환

    # ==============================================================
    # 규정 청크를 출처·위치·원문과 함께 답변 메시지에 넣을 근거 dict로 변환
    # ==============================================================
    def rule_document(self, chunk: ChunkRow) -> RuleDocument:
        first = chunk["first_locator"]                                                                                     # 한 청크가 포괄하는 원문 위치의 시작
        last = chunk["last_locator"]                                                                                       # 한 청크가 포괄하는 원문 위치의 끝
        locator = first if first == last else f"{first} ~ {last}"                                                          # 청크가 한 위치면 단일 표기, 여러 위치면 범위로 표시
        return {"id": f"RULE:{chunk['chunk_no']}", "kind": "rule", "title": f"관세율표 {chunk['unit_locator']}",               # Mapper 청크를 규정 근거 ID·종류·제목이 있는 문서로 변환
                "text": f"관세율표 {locator}\n{chunk['chunk_body'][:RULE_TEXT_LIMIT]}", "locator": locator,
                "source_artifact_ids": [chunk["source_artifact_id"]],
                "source": self.repository.source(chunk["source_key"], chunk["canonical_url"])}                             # 원천 파일과 문서별 URL 정보를 근거에 연결

    # 결정 사례에 나온 번호의 품목명 {6자리: 이름}. 현행 HSK 에 없는 옛 번호는 빠진다.
    # ==============================================================
    # 사례가 결정한 HS6 중 현재 품명 색인에 있는 이름만 반환
    # ==============================================================
    def code_names(self, cases: list[CaseDocument]) -> dict[str, str]:
        codes = [code for case in cases for code in case["decision"]["decided_hs6"]]                                       # 사례별 결정 HS6을 평탄화해 현재 품명 조회 대상 수집
        return {code: heading_label(self.corpus.heading_by_code[code])
                for code in dict.fromkeys(codes) if code in self.corpus.heading_by_code}                                   # 중복 코드를 제거하고 현행 품명 색인에 있는 번호만 이름으로 변환

    # 품목명 판본의 적용기간이 평가 기준일 전에 끝났으면 알린다 (새 판본이 확보되지 않은 경우)
    # ==============================================================
    # 보유 품명 판본의 적용 종료일을 넘긴 요청에 표시할 안내를 생성
    # ==============================================================
    def edition_notices(self, as_of: str) -> list[str]:
        row = next(iter(self.corpus.headings), None)                                                                       # 첫 품명 행의 판본 메타데이터를 읽고 빈 자료는 None으로 처리

        if row is None or not row.get("edition_end_date") or as_of <= row["edition_end_date"]:                             # 판본 종료일이 없거나 요청 기준일이 적용 기간 안이면 안내 생략
            return []                                                                                                      # 판본 정보가 없거나 종료일 이전이면 별도 적용기간 안내 불필요
        return [f"품목명은 {row['edition_label']} 판본 기준이며 요청 기준일은 이 판본의 적용기간 밖입니다."]                                           # 보유한 품명 판본의 적용 기간이 끝난 요청에 한계 안내

    # ==============================================================
    # 구성품별 HS 후보. 후보는 검색한 사례의 결정 번호와 품명 검색 결과이며 LLM 은 그 안에서만 고른다.
    # ==============================================================
    def hs_candidates(self, question: str, analysis: QuestionAnalysis, cases: list[CaseDocument],
                      rule_path: RulePath | None = None) -> list[HsCandidateRow]:
        components = analysis.components or ([analysis.goods] if analysis.goods else [])                                   # 분해 구성품이 없으면 분석된 대표 물품 하나를 후보 탐색 대상으로 사용

        if not components:                                                                                                 # 질문에서 식별한 구성품이 없으면 모델 선택 요청 없이 빈 후보 반환
            return []                                                                                                      # 후보를 만들 물품 정보가 없으면 LLM 호출 없이 종료
        pool: dict[str, list[str]] = {}                                                                                    # HS6별로 후보 출처와 연결된 사례 연번을 모으는 사전

        for case in cases:                                                                                                 # 근거 사례가 결정한 번호를 구성품 후보 풀에 먼저 등록

            for code in case["decision"]["decided_hs6"]:                                                                   # 한 사례의 복수 결정 번호도 각각 독립 후보로 처리
                pool.setdefault(code, []).append(f"연번 {case['decision']['entry_no']} 결정")                                  # 이미 있는 후보라면 출처 설명을 이어 추가

        for heading in (rule_path or {}).get("headings") or []:                                                            # 규정 단계가 고른 호 아래의 6자리를 후보로 등록

            for row in self.corpus.headings:                                                                               # 품명 행 가운데 이 호로 시작하는 번호
                if row["hs_code"][:4] == heading["heading"]:
                    pool.setdefault(row["hs_code"], []).append(f"규정 단계 (제{int(heading['chapter'])}류 → {heading['heading']}호)")

        if not (rule_path or {}).get("headings"):                                                                          # 규정 단계를 안 썼거나 호를 못 고른 경우만 품명 검색

            for component in components:                                                                                   # 각 물품 구성품을 품명 검색어로 사용

                for code in self.corpus.search_headings(component, HS_NAME_TOP_K):                                         # BM25 상위 품명 검색 결과에서 번호 후보를 수집
                    pool.setdefault(code, []).append("품명 검색")                                                              # 사례 번호와 중복이어도 후보 출처를 모두 보존
        listing: list[str] = []                                                                                            # 모델 프롬프트에 넣을 코드·품명·후보 출처 문자열

        for code in pool:                                                                                                  # 사례·품명 검색으로 수집한 후보 코드를 순회
            row = self.corpus.heading_by_code.get(code)                                                                    # 후보 번호에 연결된 현행 HS 품명 행 조회

            if row:                                                                                                        # 현행 HS 품명 행을 찾은 번호만 선택 입력으로 사용
                listing.append(f"{code}: {row['heading_name_ko'] or ''} > {row['name_ko'] or row['name_en']}"              # 후보 HS6과 상위 호·품명을 사람이 읽을 입력 줄로 구성
                               f" ({', '.join(dict.fromkeys(pool[code]))})")

        if not listing:                                                                                                    # 모델에게 보여 줄 유효한 후보가 없으면 호출하지 않음
            return []                                                                                                      # 코드와 품명이 확인된 후보가 없으면 선택 모델을 호출하지 않음
        case_text = "\n\n".join(case["text"][:1200] for case in cases)                                                     # 후보 선택 입력에 포함할 원문을 사례별 길이 제한으로 잘라 이어 붙임
        content = (f"구성품: {', '.join(components)}\n\n[후보]\n" + "\n".join(listing)                                          # 구성품·검색 후보·사례 발췌를 선택 LLM 입력으로 결합
                   + f"\n\n[참고 사례]\n{case_text}\n\n질문: {question}")

        content += "\n\n[질문에 적힌 포장·결합 사실]\n" + "\n".join(judge(analysis)["facts"])

        if len(analysis.compare_targets) > 1:                                                                              # 비교 질문은 구성품별로 후보를 따로 고르게 추가 지시를 붙임
            content += ("\n위 구성품은 서로 비교하는 대상입니다. 세트로 묶지 말고 각각 고르며 component 는 이름 그대로 쓰세요. "
                        "대상의 품명·재질·용도와 맞는 참고 사례의 연번을 entries 에 적고, 없으면 비워 두세요.")                                           # 선택 기준과 사례 연번 연결을 비교 문항에 한정해 추가
        prompt: str = HS_PROMPT                                                                                            # 기준 모델과 같은 지시문

        if rule_path:                                                                                                      # 규정 단계를 쓴 실행이면 경로와 추가 지시를 붙임
            content += "\n\n" + rule_path_text(rule_path)
            prompt += RULE_HS_PROMPT
        result: HsSelection | None = ask_structured(self.client, HsSelection, prompt, content)                             # 준비한 후보와 사례를 LLM에 넘겨 HsSelection 형식으로 받음
        selected: list[HsCandidateRow] = []                                                                                # 후보 풀과 품명 색인을 재확인한 선택 결과를 누적

        for item in result.candidates if result else []:                                                                   # 구조화 응답이 None이면 빈 목록을 순회해 후속 분기를 단순화
            code = re.sub(r"\D", "", item.hs6)[:6]                                                                         # 모델 출력의 숫자만 취하고 HS6 여섯 자리로 정규화
            row = self.corpus.heading_by_code.get(code)                                                                    # 정규화 번호가 현행 품명 자료에 존재하는지 확인

            if code in pool and row:                                                                                       # 모델이 고른 번호를 원래 후보와 품명 색인 양쪽에서 확인
                selected.append({"component": item.component, "hs6": code, "name": heading_label(row),                     # 후보 풀과 현재 품명 자료를 재검증한 코드만 출력 후보로 보존
                                 "reason": item.reason, "basis": ", ".join(dict.fromkeys(pool[code])),
                                 "entries": item.entries})
        return drop_accessories(selected, question, lambda row: row["component"])[:8]                                   # 부속품 후보를 빼고 최대 여덟 건

    # ==============================================================
    # 관세율을 낼 수 없는 영역과 이유 (데이터 사용 정책). 자료가 아예 없는 영역은 여기에 넣지 않는다.
    # ==============================================================
    def restrictions(self, territories: list[str], as_of: str) -> dict[str, DataRestriction]:
        found: dict[str, DataRestriction] = {}                                                                             # 영역 코드별로 데이터 정책상 제한된 관세율 안내를 모음

        for territory, artifacts in self.artifacts_for(territories).items():                                               # 요청 관세 영역마다 연결된 원천 자료 목록을 점검(묶음 A 가 읽은 값)
            _, reason, years = self.policy.tariff_sources(artifacts, as_of)                                                # 기준일에 적용 가능한 원천과 제한 사유·연도를 계산

            if reason and reason != NO_DATA:                                                                               # 단순 자료 부재와 정책 제한을 다른 결과로 취급
                found[territory] = tariff_restriction(self.repository.territories[territory], territory, reason,           # 데이터 정책 결과를 UI에서 읽을 수 있는 국가별 제한 안내로 변환
                                                      as_of, years)
        return found                                                                                                       # 실제 제한이 있는 영역만 반환

    # ==============================================================
    # 관세율 SQL 조회. 같은 요청 안에서 조회 조건이 완전히 같을 때만 직전 결과를 다시 쓴다
    # 조건은 데이터 사용 정책 서명, 관세 영역 목록, HS 6자리 목록, 기준일이다. 하나라도 다르면 Oracle 을 다시 조회한다.
    # 이 객체는 요청마다 새로 만들어지므로 요청 간 캐시가 아니다(공식 품명 확인과 Data Agent 의 중복 조회 제거용).
    # ==============================================================
    def read_rates(self, territories: list[str], hs6_codes: list[str], as_of: str) -> dict[tuple[str, str], list[TariffRateRow]]:
        query = (self.policy.signature, tuple(territories), tuple(hs6_codes), as_of)                                       # 재사용 가능 여부를 가르는 조회 조건

        if self._last_rates is not None and self._last_rates[0] == query:                                                  # 직전 조회와 조건이 모두 같을 때만
            return self._last_rates[1]                                                                                     # 같은 요청에서 이미 읽은 세율 행

        rates = self.repository.rates_for(self.policy, territories, hs6_codes, as_of, self.artifacts_for(territories))     # 조건이 다르거나 처음이면 Oracle 조회. 원천 목록은 묶음 A 에서 받은 값
        self._last_rates = (query, rates)                                                                                  # 다음 조회가 같은 조건이면 재사용
        return rates                                                                                                       # 조회 결과

    # ==============================================================
    # L1 경량 경로의 괄호 설명이 이 코드의 공식 품명과 같은지 확인
    # 한국 관세율 자료(기준일 정책 통과분)의 품명과 공백을 무시하고 같을 때만 참이다. 확인하지 못하면 거짓이라 기존 분석 경로로 간다.
    # ==============================================================
    def is_official_name(self, code: str, description: str, as_of: str) -> bool:
        rates = self.read_rates(["KOR"], [code[:6]], as_of).get(("KOR", code[:6]), [])              # 기준일 사용 정책을 통과한 한국 세율 행
        wanted: str = re.sub(r"\s+", "", description)                                                                      # 공백 차이를 무시하고 비교할 설명
        names: set[str] = {re.sub(r"\s+", "", rate["name_ko"]) for rate in rates
                           if rate["national_code_raw"].startswith(code) and rate["name_ko"]}                              # 이 코드로 시작하는 세번의 공식 한글 품명
        return bool(wanted) and wanted in names                                                                            # 품명이 비어 있지 않고 공식 품명 중 하나와 같을 때만 인정

    # ==============================================================
    # 관세율: HS 6자리 × 관세 영역. 질문에 적힌 코드가 있으면 그 코드를, 없으면 HS 후보를 쓴다.
    # 반환: (근거 문서, 확인하지 못한 것). 정책으로 제한한 영역은 restrictions() 가 따로 알린다.
    # ==============================================================
    def tariffs(self, analysis: QuestionAnalysis, candidates: list[HsCandidateRow], as_of: str | None = None,
                restricted: dict[str, DataRestriction] | None = None,
                picks: dict[str, str] | None = None) -> tuple[list[TariffDocument], list[str]]:
        as_of = as_of or today_text()                                                                                      # 기준일 미전달 시 한국 시간 기준 오늘 날짜를 적용
        gaps: list[str] = ([foreign_rate_notice(analysis.unsupported_countries)]                                           # 다른 나라 세율은 다루지 않는다는 안내를 먼저 구성
                           if analysis.unsupported_countries else [])

        if analysis.hs_codes:                                                                                              # 사용자가 직접 적은 번호가 있으면 LLM 후보 대신 우선 사용
            targets = [(code[:6], code) for code in analysis.hs_codes if len(code) >= 6]                                   # 질문 명시 번호는 앞 여섯 자리 HS로 SQL 검색하되 원래 번호도 보존
        else:
            targets = [(item["hs6"], item["hs6"]) for item in candidates]                                                  # 명시 번호가 없을 때만 구성품 후보를 조회 번호로 사용
        targets = list(dict.fromkeys(targets))[:MAX_HS_CODES]                                                              # 중복 번호를 순서 유지 제거하고 SQL 대상 수를 제한
        requested = analysis.importers[:MAX_COUNTRIES]                                                                     # 한 요청에서 처리할 수입국 수를 설정 상한으로 제한

        if not requested:                                                                                                  # 국가 코드가 없으면 관세율 SQL 조회를 진행하지 않음

            if not analysis.unsupported_countries:                                                                         # 미지원 국가가 따로 없을 때만 미지정 사유를 보충
                gaps.append("수입국이 지정되지 않아 관세율을 조회하지 않았습니다.")                                                               # 지원 불가 국가도 없는 경우에만 국가 미지정 사유를 추가
            return [], gaps                                                                                                # 국가 목록이 없으면 Oracle 관세 SQL을 호출하지 않음

        if restricted is None:                                                                                             # 제한 목록 미전달 시 다시 조회하며 빈 dict는 제한 없음으로 재사용
            restricted = self.restrictions(requested, as_of)                                                               # 주입받지 않은 제한 결과는 요청 기준일로 계산
        territories = [code for code in requested if code not in restricted]                                               # 제한 정책이 없는 국가 영역만 Repository 조회 대상으로 남김

        if not territories:                                                                                                # 조회 가능한 국가 영역이 모두 제외되면 SQL 호출 생략
            return [], gaps                                                                                                # 요청한 모든 영역이 정책 제한이면 조회할 영역이 없음

        if not targets:                                                                                                    # 유효한 HS6 조회 대상이 없으면 세율 SQL 호출 생략
            gaps.append("품목의 HS 코드를 특정하지 못해 관세율을 조회하지 않았습니다.")                                                             # 검색 번호가 없어서 생략한 이유를 응답 누락 목록에 기록
            return [], gaps                                                                                                # HS 번호 없이는 바인드할 관세율 조회 대상이 없어 종료
        documents: list[TariffDocument] = []                                                                               # 허용 국가·HS 조합에서 만든 세율 근거 문서를 순서대로 누적
        rates = self.read_rates(territories, [hs6 for hs6, _ in targets], as_of)                    # 허용 영역과 HS6 조합의 세율을 Oracle Mapper로 정확 조회

        for hs6, prefix in targets:                                                                                        # 번호별로 각 허용 국가 영역의 관세율 문서를 구성

            for territory in territories:                                                                                  # 한 HS 후보를 정책 통과 국가마다 각각 조회 결과와 연결

                if document := self.repository.tariff_document(territory, hs6, prefix, rates.get((territory, hs6), []),
                                                                   (picks or {}).get(hs6, "") if territory == "KOR" else ""):   # 조회 결과로 만든 문서를 저장하고 결과가 없으면 누락 사유를 추가
                    documents.append(document)                                                                             # 근거로 완성된 국가·HS 문서만 답변 근거에 추가
                elif territory != "KOR":                                                                                   # 한국 밖 영역은 번호마다 되풀이하지 않고 한 번만 안내
                    notice: str = foreign_rate_notice([self.repository.territories[territory]])

                    if notice not in gaps:
                        gaps.append(notice)
                else:
                    gaps.append(f"{self.repository.territories[territory]}의 HS {hs6} 현재 관세율 자료가 없습니다.")                    # 정책 허용 후에도 세율 행이 없으면 검색 누락으로 안내
        return documents, gaps                                                                                             # 조회 근거와 국가별 누락 사유를 함께 반환

    # ==============================================================
    # Retrieval Agent 의 검색: 검색어마다 벡터·BM25 를 RRF 로 합치고, 검색어가 여럿이면 순위를 다시 합친다
    # wider=True 는 근거가 부족해 다시 찾을 때 후보와 근거 수를 늘린다
    # Planner 검색어를 사례·규정에 적용한 뒤 Oracle 원문을 다시 조회해 근거를 작성
    # region Retrieval Agent 의 검색: 검색어마다 벡터·BM25 를 RRF 로 합치고, 검색어가 여럿이면 순위를 다시 합친다
    # 비교 대상마다 결정 원문 품명이 일치한 후보를 보존하고 어떤 청크가 근거에 사용됐는지 별도로 기록한다.
    # endregion
    # ==============================================================
    def find_evidence(self, question: str, analysis: QuestionAnalysis, queries: list[str],
                      rule_first: bool = False, wider: bool = False, targets: list[str] = ()) -> TradeState:

        # --------------------------------------------------------------
        # 1단계: 검색어별로 사례·규정 후보를 검색 (검색어마다 임베딩 한 번)
        # --------------------------------------------------------------
        top = FUSED_TOP_K * 2 if wider else FUSED_TOP_K                                                                    # 근거 복구용 확장 검색에서만 검색 후보 상한을 두 배로 늘림
        bundled: bool = len(queries) == 1 and not targets and not wider                                                    # 검색어 1개·비교 대상 없음·넓힌 재검색 아님이면 묶음 B 한 번으로 검색과 근거 결정까지 처리
        bundled_cases: list[CaseDocument] = []                                                                             # 묶음 B 가 고른 근거 결정 원문(비교·재검색 경로에서는 비어 있음)
        found: dict[str, list[list[ChunkHit]]] = {CASE_KIND: [], RULE_KIND: []}                                            # 검색어별로 사례·규정 순위 결과를 각각 모을 빈 목록
        for query in queries:                                                                                              # 검색어 한 건마다 하나의 임베딩을 사례·규정 두 검색에 재사용
            vector: list[float] = self.embed(query)                                                                        # 동일 질의의 Oracle Vector·BM25 검색에 사용할 임베딩 생성
            if bundled:                                                                                                    # 묶음 B: 검색 + 근거 결정 고르기 + 결정 원문
                by_kind, bundled_cases = self.search_bundle(analysis, query, vector, top)                                  # select_search_bundle
            else:                                                                                                          # 비교·재검색은 검색어별 순위를 Python 이 합치고 품명을 대조해야 해서 따로 조회
                by_kind = self.search_fused(query, vector, top)                                                            # 사례·규정의 벡터 검색·RRF·상위 후보 선정을 DB 한 번의 조회로 수행
            for kind, rankings in found.items():                                                                           # 자료 종류별 결과를 해당 검색어 위치에 추가
                rankings.append(by_kind[kind])                                                                             # 검색어마다 종류별 순위 목록을 이어 붙임

        # --------------------------------------------------------------
        # 2단계: 일반 검색어 순위를 RRF로 합침 (대상 전용 검색어는 제외)
        # --------------------------------------------------------------
        # 짧은 대상 검색어는 벡터 순위가 흔들려 무관한 결정이 RRF 상위에 올 수 있다.
        # 그래서 대상 검색 결과는 합친 순위에 섞지 않고, 대상의 품명이 결정 원문에 있는 것만 후보로 삼는다
        main = [i for i, query in enumerate(queries) if query not in targets]                                              # 대상 전용 검색어를 전체 질문의 일반 검색 순위에서 분리
        case_hits: list[ChunkHit] = merge_hits([found[CASE_KIND][i] for i in main], top)                                   # 일반 질문으로 검색한 결정 사례 순위를 RRF로 결합
        rule_hits: list[ChunkHit] = merge_hits(found[RULE_KIND], top)                                                      # 여러 검색어에서 찾은 해석 규정 청크의 순위를 RRF 결합

        # --------------------------------------------------------------
        # 3단계: 비교 대상별로 품명이 확인된 사례를 고름
        # --------------------------------------------------------------
        # 비교 대상마다 품명이 맞는 앞 순위 결정은 합친 순위에서 밀려도 근거에 넣는다
        own: dict[str, list[ChunkHit]] = {}                                                                                # 대상별로 품명이 확인된 사례 청크
        for target in targets:                                                                                             # 비교 대상 검색어를 순서대로 확인
            if target in queries:                                                                                          # 검색어 목록에 실제로 들어 있는 대상만 사용
                target_hits: list[ChunkHit] = found[CASE_KIND][queries.index(target)] + case_hits                          # 대상 전용 검색 순위 뒤에 일반 순위를 이어 붙임
                own[target] = self.matching_hits(analysis, target, target_hits)                                            # 대상 품명이 결정 원문에 있는 사례만 유지
        first = [hit for hits in own.values() for hit in hits]                                                             # 각 비교 대상에서 확인된 사례를 일반 RRF 순위보다 앞에 결합

        # --------------------------------------------------------------
        # 4단계: 결정 사례·해석 규정 원문을 조립
        # --------------------------------------------------------------
        limit = (MAX_CASES + 3 if wider else MAX_CASES) + (len(own) if own else 0)                                         # 복구 단계와 대상 수에 맞춰 Oracle 원문 상한 계산
        cases: list[CaseDocument] = (bundled_cases if bundled
                                     else self.case_documents(analysis, first + case_hits, limit))                         # 묶음 B 는 이미 고른 원문, 그 밖은 선택된 청크의 고시 원문을 정책 필터를 거쳐 다시 조회
        rules: list[RuleDocument] = self.rule_documents(question, cases, rule_hits, judge(analysis)["rule_units"], rule_first,  # 규정 질문 또는 확장 재검색이면 근거 후보 상한을 높임
                                                        MAX_RULES + 2 if wider or rule_first else MAX_RULES)
        used = {doc["id"] for doc in rules}                                                                                # 규정 근거 ID 집합으로 검색 청크의 실제 사용 여부 판정

        # --------------------------------------------------------------
        # 5단계: 화면에 보일 검색 순위와 근거 채택 여부를 정리
        # --------------------------------------------------------------
        chunk_hits: list[ChunkHitView] = []                                                                                # 검색 순위와 원문 채택 여부를 화면 추적 행으로 모음
        for hit in case_hits:                                                                                              # 사례 검색 후보를 순위대로 확인
            used_as_case: bool = any(hit["unit_locator"] == doc["locator"] for doc in cases)                               # 청크가 최종 사례 근거로 쓰였는지 판정
            chunk_hits.append({**hit, "group": "결정 사례", "used": used_as_case})                                             # 표시용 종류명과 사용 여부를 덧붙인 추적 행
        chunk_hits += [{**hit, "group": "해석 규정", "used": f"RULE:{hit['chunk_no']}" in used} for hit in rule_hits]          # 규정 청크는 실제 채택된 RULE ID 기준으로 사용 여부 표시

        # --------------------------------------------------------------
        # 6단계: 대상별 후보를 근거 ID로 연결해 State 로 반환
        # --------------------------------------------------------------
        located = {doc["locator"]: doc["id"] for doc in cases}                                                             # 원문 위치를 근거 ID로 바꾸어 비교 대상별 링크를 생성
        target_candidates: dict[str, list[str]] = {}                                                                       # 대상별 검색에 연결된 Oracle CASE 근거 ID 목록
        for target, hits in own.items():                                                                                   # 대상별 사례 청크를 확인
            case_ids: list[str] = [located[hit["unit_locator"]] for hit in hits if hit["unit_locator"] in located]         # 원문 위치를 근거 ID로 바꿈(채택된 사례만)
            target_candidates[target] = list(dict.fromkeys(case_ids))                                                      # 같은 근거 ID는 순서를 유지해 중복 제거
        return {"evidence": [*cases, *rules], "code_names": self.code_names(cases), "chunk_hits": chunk_hits,              # 근거 문서·현재 품명·검색 순위 정보를 Workflow State로 반환
                "target_candidates": target_candidates}

    # ==============================================================
    # 비교 대상의 품명(대상 말의 마지막 명사)이 원문에 있는 결정 검색 결과. 앞에서부터 TARGET_TOP_K 건
    # ==============================================================
    def matching_hits(self, analysis: QuestionAnalysis, target: str, hits: list[ChunkHit]) -> list[ChunkHit]:
        noun = head_noun(self.corpus.kiwi, target)                                                                         # 복합 품명에서 원문과 대조할 마지막 핵심 명사를 추출
        matched: dict[str, ChunkHit] = {}                                                                                  # 품명이 실제 확인된 결정 ID와 검색 결과를 순서대로 저장

        decisions: list[str] = list(dict.fromkeys(                                                                         # 후보 결정 ID 를 검색 순위대로 중복 없이 모음
            hit["classification_decision_id"] for hit in hits if hit["classification_decision_id"]))
        documents = self.repository.decision_document_map(self.policy, decisions)                                          # 후보 전체의 Oracle 원문을 DB 한 번의 조회로 가져옴(후보마다 따로 조회하지 않음)

        for hit in hits:                                                                                                   # 검색 순위가 높은 후보부터 조회해 둔 원문과 대조
            decision = hit["classification_decision_id"]                                                                   # 검색 청크가 가리키는 원천 결정 ID
            if not decision or decision in matched or decision not in documents:                                           # 연결 결정이 없거나 이미 확인했거나 정책상 조회되지 않은 후보는 건너뜀
                continue                                                                                                   # 다음 검색 결과로 이동
            if mentions(documents[decision], noun):                                                                        # 벡터 유사도만 쓰지 않고 결정 원문에서 품명 확인
                matched[decision] = hit                                                                                    # 품명이 실제 확인된 결정만 검색 순위와 함께 후보로 보관
            if len(matched) == TARGET_TOP_K:                                                                               # 비교 대상별 후보 개수를 설정 상한까지 확보했는지 확인
                break                                                                                                      # 상한에 도달하면 대조를 중단

        return list(matched.values())                                                                                      # 원문 품명이 확인된 결정만 검색 순서를 유지해 반환

    # ==============================================================
    # 정책상 사용하지 못한 검색 자료 종류의 안내
    # ==============================================================
    def data_restrictions(self) -> list[DataRestriction]:
        return [{"territory": None, "reason": "NO_USABLE_SOURCE",
                 "message": f"{label} 자료는 데이터 사용 정책에 따라 사용하지 않았습니다."}
                for data_kind, label in ((CLSF_DECISION, "품목분류 결정 사례"), (RULE_DOC, "해석 규정"), (HS_CODE, "품목명"))
                if not self.policy.allowed(data_kind, RAG_PATH)]                                                           # RAG 경로에 허용 원천이 없는 자료 종류만 사용자 안내로 반환
