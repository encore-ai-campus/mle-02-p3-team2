"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ supervisor ⇄ planner / retrieval_agent / graph_agent / rule_agent / data_agent / answer_agent / verification_agent
                       └──(종료)──→ output_guard → END
질문과 실행 결과에 따라 거치는 Agent 가 다릅니다. Agent 가 읽고 쓰는 State 항목은 AGENT_STATE 에 있고,
선언하지 않은 항목을 쓰면 실행을 중단합니다. 객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다.

답을 빨리 내려고 서로 기다릴 필요가 없는 일은 미리 시작해 겹쳐 돌린다 (노드 순서·안전 검사 순서는 그대로):
    입력 검사 ∥ 질문 분석 · 규정 단계 ∥ 근거 검색·그래프 · 문서 검사 ∥ 답변 생성 · 검증 ∥ 출력 검사
미리 한 일의 결과는 앞 검사를 통과했을 때만 쓰고, 검사에 걸리면 버린다. 이어서 답하는 차례는 물품이 같으면
앞 차례의 근거 검색·그래프 결과를 다시 쓴다(search_reuse).
"""

import logging                                                                                                            # Agent 실행 단계와 실패 원인을 터미널에 기록
import re                                                                                                                 # 물품 이름 비교 전에 공백·기호를 지움
from collections.abc import Callable                                                                                      # 화면에 진행 단계를 알리는 함수 타입
from concurrent.futures import Future, ThreadPoolExecutor                                                                 # 미리 시작하는 일(질문 분석·규정 단계·안전 검사)을 다른 스레드에서 실행
from contextvars import copy_context                                                                                      # 미리 한 일도 같은 요청의 성능 기록·Trace 에 남도록 컨텍스트를 넘김
from time import perf_counter                                                                                             # Agent별 처리 시간을 측정

from langchain_core.callbacks import BaseCallbackHandler                                                                  # LLM 실행 callback으로 사용량 응답을 수신
from langchain_core.messages import BaseMessage                                                                           # 채팅 모델에 보내는 메시지 목록의 원소 타입
from langchain_core.outputs import LLMResult                                                                              # 채팅 모델 호출 결과(토큰 사용량 포함)
from langgraph.graph import END, START, StateGraph                                                                        # 노드·Edge·종료 조건을 가진 StateGraph 구성
from langgraph.graph.state import CompiledStateGraph                                                                      # StateGraph.compile() 이 반환하는 실행 가능한 그래프

from . import trade_supervisor_service as supervisor                                                                      # State를 읽고 다음 Agent를 고르는 규칙
from ..model.agent_state_model import (AgentLogEntry, AgentNode, AgentWork, DataRestriction, GuardResult, LlmUsage, SearchPlan,
                                        SearchReuse, SupervisorUpdate, TradeState, VerificationReport)                    # Agent 공유 자료형. TradeState 는 Supervisor 와 순환하지 않도록 model 에 둔다
from ..model.evidence_model import CaseDocument, EvidenceDocument, RagDocument, TariffDocument                            # 근거 문서 자료형
from ..model.search_model import HsCandidate                                                                              # 구성품별 HS 후보 자료형
from ..model.graph_model import GraphSearchResult, GraphTrace                                                             # 그래프 탐색 결과 자료형
from .question_analysis_service import QuestionAnalysis                                                                   # Planner 분석 dict를 검증된 자료형으로 복원
from .trade_classification_service import judge                                                                           # 판단 유형과 확정 상태
from .. import mlflow_trace                                             # 의도·후보 트리 요약을 MLflow 에 적음
from ..tracing import note_span, traced                                                                                  # Langfuse trace 접근과 노드별 실행 추적
from ..performance import add_stage                                                                                       # compile 시간을 요청 성능 기록에 추가
from .question_intent_service import is_unclear                                                         # 되물을 질문인지
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, PROCEDURE_SOURCE, WITHHELD_ANSWER, TradeAnswerService,
                                   build_notices, direct_answer)                                                          # 답변과 정책 안내 생성
from .trade_graph_search_service import TradeGraphSearchService, relations_of                                             # Graph Agent의 탐색 구현과 Oracle 원문이 연결된 관계 설명을 가져옴
from .trade_guard_service import BLOCKED_ANSWER, TradeGuardService                                                        # 질문·문서·최종 답변 안전 검사
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 검색 계획 수립
from .trade_search_service import TradeSearchService, drop_contradicted                                                          # 문서·HS 코드·관세 자료 검색
from ..model.classification_state_model import STAGE_LABELS
from .hs_code_util import masked_code                                                                                     # 화면 번호 표기
from .trade_classification_stage_service import ClassificationStageService, SixStep, StageJudge, StageResult, current_code, evidence_codes, finish_case, national_picks  # 분류 단계 전환과 완료 판단
from .trade_verification_service import TradeVerificationService                                                          # 생성 답변의 근거와 정책 검증
from .trade_evidence_grade_service import ADVANCE_RULING, GRADE_LABELS, GRADE_NOTES, answer_badge, branch_points, final_grades, grade_candidates  # 근거 등급·갈림 지점·사전심사 안내
from .trade_followup_service import (answer_follow_up, follow_context, follow_questions, is_follow_up, needs_new_tree, new_tree_note, only_asks,
                                      remember_answer)
from .trade_candidate_tree_service import (TreeRuleNavigator, apply_picks, apply_selection, ask_review, build_nodes, candidate_rows, checked_review, closer_checker,
                                           checked_tree, is_asking, keep_goods, review_content, review_rows, screen_text, similar_cases, description_reference, with_details)
from .trade_rule_navigation_service import WHOLE_KINDS, fact_source
from .trade_rule_navigation_service import RuleNavigator, question_with_facts, tidy_choices, with_said                    # 규정 단계(류 → 주 → 호)와 사용자 답 붙이기
from ..detail_log import write                                                                                           # 후보 트리를 다시 찾은 사유 기록
from ..config import HS_NAME_TOP_K, RULE_MAX_FOLLOWUPS, RULE_NOTE_BUDGET, RULE_NOTE_UNITS                                                     # 품명 검색·규정 문서 상한
from ..model.rule_model import ChoiceAnswers, RulePath                                                                    # 사용자 답과 규정 단계 결과
from ..model.evidence_model import RuleDocument                                                                           # 규정 단계가 덧붙이는 부·류의 주 문서

logger = logging.getLogger(__name__)                                                                                      # Supervisor 배정과 단계 오류를 기록
MISSING_DECISION = "고시 연번 {} 결정은 원문을 근거로 가져오지 못해 내용을 확인하지 못했습니다."                        # 연번을 적은 질문의 근거 부족 안내


# ==============================================================
# 질문에 적은 고시 연번 가운데 근거 문서가 없는 것을 안내 문장으로 만든다
# 원문 본문이 없거나 사용할 수 없는 결정은 Repository 가 근거에서 빼므로, 답변이 그 내용을 채우지 않게 알린다.
# 모두 근거가 있으면 None 이다.
# ==============================================================
def missing_decision_notice(entry_numbers: list[int], documents: list) -> str | None:
    shown = {doc["decision"]["entry_no"] for doc in documents if doc["kind"] == "case"}                                  # 근거로 가져온 결정 연번
    missing = [str(number) for number in dict.fromkeys(entry_numbers) if number not in shown]                              # 중복 없이 빠진 연번
    return MISSING_DECISION.format(", ".join(missing)) if missing else None

OUT_OF_SCOPE_ANSWER = "품목분류, 관세율표 해석 규정, 관세율에 대한 질문에만 답할 수 있습니다."                                                         # 업무 범위 밖 질문을 안전하게 종료할 때 사용하는 안내
STEP_LIMIT_ANSWER = "처리 단계가 상한을 넘어 답변을 보류합니다."                                                                            # Supervisor 배정 횟수 제한을 넘었을 때 반환할 문구
RECURSION_LIMIT = 50                                                                                                      # Supervisor 상한보다 넉넉한 그래프 안전장치
EARLY_WORKERS = 3                                                                                                         # 미리 시작하는 일을 동시에 돌리는 스레드 수 (한 요청에 겹치는 일은 많아야 2개)
REUSE_PLAN_KEYS = ("search", "graph", "rule_first", "wider", "targets", "concept")                                        # 이 계획 값이 앞 차례와 같아야 검색·그래프 결과를 다시 쓴다

# 화면에 보일 진행 단계 (다음에 도는 노드 → 실제 구성 요소 이름). 코드에 있는 단계만 적는다 (2026-12-22 사용자 요청)
STEP_LABELS = {"said": "입력 말 나누기: 사실·질문·모름 (LLM)",                                                                        # 입력창에 쓴 말을 나누는 모델 호출
               "input_guard": "입력 가드레일 (Guardrails) · 질문 분석 함께 시작",                                                       # 입력 안전 검사 (질문 분석은 다른 스레드에서 미리 시작)
               "planner": "질문 분석·검색 계획 (Planner · LLM)",                                                                  # 질문 분석과 검색 계획
               "retrieval_agent": "관세청 품목분류 고시·해석 규정 검색 (Retrieval · 키워드+벡터)",                                            # 관세청 품목분류 고시·해석 규정 검색
               "graph_agent": "고시 사이 관계 따라가기 (Graph Agent · Neo4j)",                                                      # 재변경·관련 고시 관계 탐색
               "rule_agent": "규정 탐색: 류 → 부·류의 주 → 호 (Rule Agent · LLM)",                                                  # 규정 단계로 후보 호와 갈림 질문
               "data_agent": "HS 후보 선정·관세율 조회 (Data Agent · Neo4j)",                                                      # HS 후보와 관세율 SQL 조회
               "answer_agent": "답변 작성 + 근거 자료 가드레일 (Answer Agent)",                                                       # 답변 작성과 근거 문서 지시문 검사
               "verification_agent": "근거 검증 (Verification Agent)",                                                        # 답변이 근거와 맞는지 검증
               "output_guard": "출력 가드레일 (Guardrails) · 근거 등급"}                                                            # 출력 안전 검사와 근거 등급 확정
GRADE_NAMES = {"A": "고시 일치", "B": "고시 유사", "C": "관세율표 기준", "보류": "확인 필요"}                                                 # 결과 줄에 쓰는 근거 등급 이름
VERDICT_NAMES = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",                              # 검증 판정 코드 -> 화면 이름
                 "conflicting": "근거끼리 모순", "unavailable": "검증 실행 실패", "policy_violation": "정책 위반",
                 "invalid_data": "조회 결과 오류"}                                                                              # 검증 판정 이름
STOP_NAMES = {"unsafe_input": "위험한 질문으로 판단해 멈춤", "out_of_scope": "품목분류·관세와 무관한 질문이라 멈춤",                                  # 가드레일이 멈춘 이유 코드 -> 쉬운 말
              "unsafe_document": "검색 자료에 모델을 조종하는 지시문이 있어 멈춤", "unsafe_output": "답변이 안전 검사에 걸려 내보내지 않음"}


# ==============================================================
# 노드 하나가 끝났을 때 화면 진행 칸에 붙일 짧은 결과 (State 값으로만, 원문·프롬프트는 쓰지 않음)
#   반환 (문구, 색) 또는 None. 색은 gray(보통)·green(통과)·red(멈춤)·orange(다시)
# ==============================================================
def step_result(node: str, update: dict, before: dict) -> tuple[str, str] | None:
    reason: str = update.get("blocked_reason") or update.get("withheld_reason") or ""                                     # 이 노드가 남긴 차단·보류 사유 (없으면 빈 문자열)
    if update.get("status") in ("BLOCKED", "WITHHELD") and reason in STOP_NAMES:                                          # 가드레일이 멈춘 경우: 어느 검사가 왜
        return STOP_NAMES[reason], "red"                                                                                  # 어느 검사가 왜 멈췄는지 빨간 글씨로
    if node == "input_guard":                                                                                             # 입력 가드레일을 통과했으면
        return "통과", "green"                                                                                              # 통과 (초록)
    if node == "planner":                                                                                                 # 질문 분석·계획 노드
        plan: dict | None = update.get("plan")                                                                            # 이번 계획 (범위 밖이면 None)
        if is_unclear(update.get("analysis")):
            return "무엇을 찾는지 알 수 없어 되물음", "gray"
        if (update.get("analysis") or {}).get("procedure"):                                                               # 물품 없는 FTA·관세 절차 질문
            return "물품 없는 절차 질문: 고정 안내", "gray"                                                                           # 검색 없이 안내문으로 답함
        if plan is None:                                                                                                  # 계획이 없으면
            return "업무 범위 밖으로 판단", "red"                                                                                  # 업무 범위 밖
        work: list[str] = [name for key, name in (("search", "고시·규정 검색"), ("rule_navigation", "규정 탐색"),                   # 계획에서 켜진 일만 이름으로
                                                 ("data", "HS 후보·세율 조회")) if plan.get(key)]
        head: str = "검색 범위를 넓혀 다시 계획" if plan.get("wider") else "계획"                                                      # 재검색이면 범위를 넓힌 계획
        return f"{head}: {' → '.join(work) or '검색 없음'}", "gray"                                                           # "계획: A → B"
    if node == "retrieval_agent":                                                                                         # 고시·규정 검색 노드
        evidence: list = update.get("evidence") or []                                                                     # 검색된 근거 문서
        cases: list[str] = [doc["id"].removeprefix("CASE:") for doc in evidence if doc.get("kind") == "case"]             # 관세청 품목분류 고시 연번 목록 (CASE:연번에서 앞부분 뺌)
        rules: int = sum(1 for doc in evidence if doc.get("kind") == "rule")                                              # 해석 규정 문서 수
        first: str = f" (연번 {cases[0]}{' 외' if len(cases) > 1 else ''})" if cases else ""                                 # 첫 연번과 "외"
        return f"관세청 품목분류 고시 {len(cases)}건{first} · 해석 규정 {rules}건", "gray"                                               # 고시 N건 · 규정 N건
    if node == "graph_agent":                                                                                             # 고시 관계 탐색 노드 (그래프 패키지에만 있음)
        found: int = len(update.get("graph_documents") or [])                                                             # 관계를 따라 더 읽은 고시 문서 수
        return f"관계를 따라 고시 {found}건 더 읽음", "gray"                                                                         # 그래프에서 더 읽은 고시 수
    if node == "rule_agent":                                                                                              # 규정 탐색 노드
        path: dict = update.get("rule_path") or {}                                                                        # 류 → 주 → 호 경로
        case: dict | None = update.get("classification")                                                                  # 분류 상태 (없으면 고른 호만 보임)
        if case:                                                                                                          # 물품마다 지금 단계와 정한 자리까지의 번호
            return " / ".join(f"{STAGE_LABELS[item['stage']]} 단계 {masked_code(current_code(item))}" for item in case["items"]
                              if not item["reference_only"]) + f" · 확인할 질문 {len(case['questions'])}개", "gray"
        headings: list[str] = [masked_code(row["heading"]) for row in path.get("headings") or []]                                      # 고른 호 4자리 목록
        shown: str = f" ({' · '.join(headings[:3])}{' 외' if len(headings) > 3 else ''})" if headings else ""              # 호는 3개까지 보이고 나머지는 "외"
        return (f"류 {len(path.get('chapters') or [])}개 → 호 {len(headings)}개{shown} · 갈림 질문 {len(path.get('questions') or [])}개"  # 류 수 → 호 수 · 갈림 질문 수 (모델 대신 다른 방법을 썼으면 덧붙임)
                + (" · 모델 대신 다른 방법 씀" if path.get("fallback") else "")), "gray"
    if node == "data_agent":                                                                                              # HS 후보·관세율 조회 노드
        candidates: list[str] = list(dict.fromkeys(masked_code(row['hs6']) for row in update.get("hs_candidates")  # 후보 6자리를 8482.10 꼴로 (이 노드가 안 바꿨으면 앞 State 값)
                                                   or before.get("hs_candidates") or [] if row.get("hs6")))
        tariffs: int = len(update.get("tariffs") or [])                                                                   # 관세율 문서 수
        if before.get("classification"):                                                                                  # 단계보다 아래 번호를 미리 보이지 않음
            candidates = [masked_code(code) for item in before["classification"]["items"] if not item["reference_only"] and (code := current_code(item))]
        names: str = f": {' · '.join(candidates[:3])}{' 외' if len(candidates) > 3 else ''}" if candidates else ""         # 후보 번호는 3개까지
        return f"후보 {len(candidates)}개{names} · 관세율 {tariffs}건", "gray"                                                   # 후보 N개: 번호 · 관세율 N건
    if node == "answer_agent":                                                                                            # 답변 작성 노드
        checked: bool = before.get("recovery") not in ("regenerate", "template_fallback")                                 # answer_work 와 같은 조건으로 근거 자료 검사를 돌림
        mode: str = "정형 답변 (모델 호출 없음)" if update.get("answer_mode") == "template" else "모델로 작성"                           # 정형 답변인지 모델 답변인지
        return mode + (" · 근거 자료 가드레일 통과" if checked else " · 앞 검증 지적 반영해 다시 씀"), "gray"                                  # 근거 자료 검사를 돌렸는지까지
    if node == "verification_agent":                                                                                      # 근거 검증 노드
        report: dict = update.get("verification") or {}                                                                   # 이번 검증 판정
        verdict: str = report.get("verdict") or ""                                                                        # 판정 코드
        count: str = f" ({report['attempts']}번째)" if (report.get("attempts") or 1) > 1 else ""                            # 두 번째 검증부터 횟수 표시
        if verdict == "supported":                                                                                        # 근거와 맞으면
            return f"근거와 일치{count}", "green"                                                                              # 초록
        problems: int = len(report.get("problems") or [])                                                                 # 걸린 문제 수
        return f"{VERDICT_NAMES.get(verdict, verdict)} {problems}건{count} → 다시 검색·작성하거나 보류", "orange"                     # 판정 이름·문제 수 (Supervisor 가 다시 할지 보류할지 정함)
    if node == "output_guard":                                                                                            # 출력 가드레일 노드
        if before.get("status") != "ANSWERED":                                                                            # 보류·차단이면 출력 검사는 돌지 않음
            return f"답변 보류라 검사 건너뜀{' · 근거 등급 ' + GRADE_NAMES[update['badge']] if update.get('badge') in GRADE_NAMES else ''}", "gray"  # 보류면 출력 검사를 돌리지 않음
        grade: str = f" · 근거 등급 {GRADE_NAMES[update['badge']]}" if update.get("badge") in GRADE_NAMES else ""             # 확정된 근거 등급 이름
        return f"통과{grade}", "green"                                                                                      # 통과 · 근거 등급
    return None                                                                                                           # 결과를 붙이지 않는 노드 (Supervisor 등)

# 재변경 후보를 확정 이력으로 읽지 않도록 프로그램이 직접 알린다 (LLM 문장에 맡기지 않음)

# ==============================================================
# 원문을 확보한 그래프 경로 중 재변경 후보가 있을 때 답변에 유의 문구를 추가
# 경로만 있고 근거 ID가 없는 항목은 답변에 사용하지 않으므로 이 안내의 조건에서 제외한다.
# ==============================================================
def graph_notices(graph: GraphTrace | None) -> list[str]:
    candidates = any(not path["confirmed"] for step in (graph or {}).get("traversals", [])
                     for path in step["paths"] if path.get("evidence_id"))
    return ["재변경 후보는 같은 종전공문을 인용한 결정일 뿐이며 확정된 법적 변경 이력이 아닙니다."] if candidates else []


# ==============================================================
# 물품 이름을 비교하기 좋게 공백·기호를 지우고 소문자로
# ==============================================================
def squash_name(text: str) -> str:
    return re.sub(r"[\W_]+", "", text or "").lower()                                                                      # 글자·숫자만 남김 (한글 포함)


# ==============================================================
# 이름 둘이 같은 물품인지: 같거나, 한쪽이 다른 쪽 끝에 붙은 꾸밈만 더한 경우
# 한국어 물품 이름은 핵심 명사가 끝에 온다. "플라스틱 병에 담긴 레몬주스"는 "레몬주스"와 같은 물품으로 보고,
# "휴대폰 케이스"와 "휴대폰"은 끝 명사가 달라 다른 물품으로 본다.
# ==============================================================
def same_name(old: str, new: str) -> bool:
    before, after = squash_name(old), squash_name(new)                                                                    # 비교용 이름
    return bool(before and after) and (after.endswith(before) or before.endswith(after))                                  # 빈 이름은 같다고 보지 않음


# ==============================================================
# 앞 차례와 이번 차례의 질문 분석이 같은 물품을 가리키는지 (이어서 답할 때 앞 검색 결과를 다시 쓸지 정함)
# 물품 이름·구성품이 같은 물품이고, 질문 종류·질문에 적힌 HS 코드·고시 연번이 그대로일 때만 True.
# 사용자가 새로 알려 준 사실로 물품 자체가 바뀌면("사실 휴대폰 케이스예요") False 라서 처음부터 다시 검색한다.
# ==============================================================
def same_goods(old: dict, new: dict, names: bool = True) -> bool:
    if old.get("question_kind") != new.get("question_kind"):                                                              # 물품 질문 ↔ 개념 질문이 바뀜
        return False

    for key in ("hs_codes", "entry_numbers"):                                                                             # 검색 시작점을 바꾸는 값은 그대로여야 함
        if sorted(map(str, old.get(key) or [])) != sorted(map(str, new.get(key) or [])):
            return False

    if not names:                                                                                                         # 이름 비교 없이 질문 종류·HS 코드·고시 연번만
        return True

    if not same_name(old.get("goods", ""), new.get("goods", "")):                                                         # 대표 물품
        return False
    before: list[str] = [part for part in old.get("components") or [] if squash_name(part)]                               # 앞 차례 구성품
    after: list[str] = [part for part in new.get("components") or [] if squash_name(part)]                                # 이번 차례 구성품
    return (all(any(same_name(one, other) for other in before) for one in after)
            and all(any(same_name(one, other) for other in after) for one in before))                                     # 구성품이 서로 빠짐없이 대응


# Agent 별 State 책임: (읽는 항목, 쓰는 항목)

# --------------------------------------------------------------
# Graph Agent가 읽고 쓰는 State
# Planner가 검색 종류를 정하고, 검색이 필요하면 Retrieval Agent가 Oracle 시작 사례를 먼저 얻는다.
# Graph Agent는 상태·경로와 별도로 Oracle에서 확보한 새 문서 목록을 반환한다.
# region Graph Agent가 읽고 쓰는 State
# Data Agent의 비교 후보 선정은 최초 Oracle 사례 목록을 사용하고, 답변 직전에는 그래프 문서도 전체 근거에 합친다.
# endregion
# --------------------------------------------------------------
AGENT_STATE = {
    "planner": (("question", "plan", "previous_problems", "replan"),
                ("analysis", "reference", "plan", "restrictions", "replan")),
    "retrieval_agent": (("question", "analysis", "plan"),
                        ("evidence", "code_names", "chunk_hits", "target_candidates", "gaps")),
    "graph_agent": (("question", "analysis", "plan", "evidence", "code_names", "gaps"),
                    ("graph", "graph_documents", "code_names", "gaps")),
    "rule_agent": (("question", "analysis", "evidence", "choices", "rule_path", "reference"),
                   ("rule_path", "hs_candidates", "evidence", "badge", "branch_points", "classification", "code_lists",
                    "status", "blocked_reason", "answer")),
    "data_agent": (("question", "analysis", "plan", "reference", "restrictions", "evidence", "code_names", "hs_candidates",
                    "target_candidates", "gaps", "classification"),
                   ("hs_candidates", "code_names", "tariffs", "gaps", "target_evidence")),
    "answer_agent": (("question", "analysis", "documents", "hs_candidates", "code_names", "gaps", "restrictions",
                      "rule_path", "badge", "branch_points", "classification", "recovery", "previous_problems", "plan", "target_evidence", "graph", "choices"),
                     ("answer", "grounds", "status", "blocked_reason", "answer_mode", "classification")),
    "verification_agent": (("question", "answer", "grounds", "documents", "hs_candidates", "restrictions",
                            "analysis", "plan", "reference", "target_evidence", "graph"),
                           ("verification", "verification_history")),
}                                                                                                                         # Agent별 State 읽기·쓰기 권한을 감싸는 공통 검증기가 참조하는 계약표


# ==============================================================
# 요청에 설치한 LangChain Callback으로 채팅 모델의 완료 호출과 입출력 토큰을 집계
# ==============================================================
class UsageMeter(BaseCallbackHandler):
    """LangChain 채팅 모델 호출 수와 토큰. Guardrails 와 임베딩 호출은 들어가지 않는다 (Langfuse 에서 확인)."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    totals: LlmUsage                                                                                                      # 현재 요청의 LangChain 호출 수와 입출력 토큰 합계

    # ==============================================================
    # LLM 호출·입출력 토큰 합계를 0으로 초기화
    # ==============================================================
    def __init__(self) -> None:
        self.totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}                                                 # 이 Workflow 요청의 누적 사용량

    # ==============================================================
    # LLM 호출이 끝날 때 실제 응답의 usage_metadata를 누적
    # ==============================================================
    def on_llm_end(self, response: LLMResult, **kwargs: object) -> None:
        self.totals["calls"] += 1                                                                                         # 성공 응답 한 건의 호출 수를 더함
        generation = response.generations[0][0]                                                                           # LLM이 돌려준 첫 번째 응답 후보
        message: object | None = getattr(generation, "message", None)                                                     # SDK 응답에 메시지가 없으면 None
        usage: dict[str, int] = getattr(message, "usage_metadata", None) or {}                                            # 사용량 정보가 없으면 빈 사용량으로 처리
        for key in ("input_tokens", "output_tokens"):
            self.totals[key] += usage.get(key, 0)                                                                         # API가 제공하지 않은 토큰 값은 0으로 누적


# ==============================================================
# 앞 차례의 근거 검색·그래프 결과를 이번 차례에 다시 쓰지 못하는 이유 (다시 써도 되면 빈 문자열)
# 같은 데이터 사용 정책, 같은 검색 계획 값(REUSE_PLAN_KEYS), 같은 물품(same_goods)이어야 다시 쓴다.
# ==============================================================
def reuse_blocker(reuse: SearchReuse, signature: str, plan: SearchPlan, analysis: dict, clicked_only: bool = False) -> str:
    if reuse["signature"] != signature:
        return "데이터 사용 정책이 바뀜"

    if any(reuse["plan"].get(key) != plan.get(key) for key in REUSE_PLAN_KEYS):
        return "검색 계획이 바뀜"
    if same_goods(reuse["analysis"], analysis):
        return ""
    if clicked_only and same_goods(reuse["analysis"], analysis, names=False):                                             # 화면에서 고른 답만 더했으면 같은 물품(모델이 이름만 바꿔 쓴 것)
        return ""
    return "물품이 바뀜"


# ==============================================================
# 선택된 HS 후보와 원문 결정 사례를 비교 대상별 근거로 확정
#   입력: Planner 대상 목록, Agent가 고른 후보, Oracle 결정 사례
#   반환: 대상별로 선택 근거와 결정 코드가 동시에 일치한 사례 ID
# ==============================================================
def confirm_targets(targets: list[str], candidates: list[HsCandidate], cases: list[CaseDocument]) -> dict[str, list[str]]:
    """대상별 근거: HS 선택이 그 대상의 사례로 지목했고, 그 결정 번호가 대상의 후보 번호와도 맞는 것만."""
    confirmed: dict[str, list[str]] = {}                                                                                  # 대상별 확인 결과를 담을 새 dict

    for target in targets:
        own: list[HsCandidate] = [item for item in candidates                                                             # 공백 차이를 없애 같은 대상 후보만 선택
                                 if "".join(item["component"].split()) == "".join(target.split())]
        entries: set[int] = {entry for item in own for entry in item.get("entries", [])}                                  # 후보가 근거로 지정한 결정 연번 집합
        codes: set[str] = {item["hs6"] for item in own}                                                                   # 해당 대상에 선택된 HS 6자리 집합
        confirmed[target] = [case["id"] for case in cases if case["decision"]["entry_no"] in entries
                             and codes & set(case["decision"]["decided_hs6"])]                                            # 연번과 결정 HS 코드가 둘 다 맞는 사례만 유지
    return confirmed                                                                                                      # 비교 대상별로 검증된 ID 목록 반환


# ==============================================================
# 요청마다 새로 조립되는 Multi-Agent StateGraph Workflow
# ==============================================================
class TradeWorkflowService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    planner: TradePlannerService                                                                                          # 질문 분석과 최초·복구 검색 계획 작성
    search: TradeSearchService                                                                                            # 정책이 허용하는 Oracle 근거·코드·세율 검색
    graph: TradeGraphSearchService                                                                                        # Neo4j 경로와 Oracle 원문을 연결하는 Graph Agent 의존성
    answer: TradeAnswerService                                                                                            # 원문과 관계 정보를 메시지로 조립해 응답 생성
    verification: TradeVerificationService                                                                                # 현재 답변의 정책·근거 및 재변경 후보 오인을 검사
    guard: TradeGuardService                                                                                              # 질문·문서·검증된 답변의 안전 검사
    stage: str                                                                                                            # 오류 로그가 보여 줄 현재 노드 이름
    usage: UsageMeter                                                                                                     # LangGraph 실행 콜백으로 등록하는 요청별 토큰 집계
    pool: ThreadPoolExecutor | None                                                                                       # 미리 시작하는 일을 돌리는 스레드 (처음 쓸 때 만들고 run 이 끝날 때 닫음)
    early: list[Future]                                                                                                   # 이번 요청에서 미리 시작한 일 전부 (끝날 때 남은 일을 기다림)
    said: str                                                                                                             # 이번 차례에 직접 쓴 말의 원문 (입력 검사용)
    before_said: ChoiceAnswers                                                                                            # 그 말을 더하기 전의 답 (입력 검사에 막히면 되돌림)
    early_plan: Future | None                                                                                             # 입력 검사와 함께 시작한 질문 분석·계획
    early_path: tuple[RuleNavigator, Future] | None                                                                       # 근거 검색과 함께 시작한 규정 단계
    early_output: tuple[str, Future] | None                                                                               # 검증과 함께 시작한 출력 검사 (검사한 답변, 결과)
    reuse: SearchReuse | None                                                                                             # 앞 차례의 근거 검색·그래프 결과 (이어서 답하는 차례만)
    reused: SearchReuse | None                                                                                            # 다음 차례에 넘길 이번 차례의 근거 검색·그래프 결과
    marks: dict[str, dict[str, bool]]                                                                                     # Agent 실행 기록에 덧붙일 표시 (미리 시작함·다시 씀)
    progress: Callable[[str], None] | None                                                                                # 화면에 진행 단계를 알리는 함수 (없으면 알리지 않음)

    # ==============================================================
    # Controller가 조립한 Oracle 검색·그래프 탐색·답변·검증·안전 검사 객체를 주입받음
    # 모든 요청에 별도 단계 이름과 토큰 집계 객체를 준비한다.
    # ==============================================================
    def __init__(self, planner: TradePlannerService, search: TradeSearchService, graph: TradeGraphSearchService,
                 answer: TradeAnswerService, verification: TradeVerificationService, guard: TradeGuardService) -> None:
        self.planner = planner                                                                                            # 질문 분석과 초기·복구 계획 담당
        self.search = search                                                                                              # Oracle 검색과 정책·HS·세율 조회 담당
        self.graph = graph                                                                                                # Neo4j 관계와 Oracle 원문 연결 담당
        self.answer = answer                                                                                              # 근거 기반 답변 생성 담당
        self.verification = verification                                                                                  # 생성 답변과 원문·관계 설명 대조
        self.guard = guard                                                                                                # 질문·근거·응답 안전 검사 담당
        self.stage = "input_guard"                                                                                        # 오류 로그의 실패 단계
        self.usage = UsageMeter()                                                                                         # 실행 설정의 callbacks에 전달할 요청 단위 토큰 집계
        self.reset_early()                                                                                                # 미리 할 일·앞 차례 결과·진행 알림을 비움
        self.progress = None

    # ==============================================================
    # 요청 한 건이 쓰는 미리 할 일·앞 차례 결과 표시를 비움 (생성할 때와 run 을 시작할 때)
    # ==============================================================
    def reset_early(self) -> None:
        self.pool, self.early = None, []                                                                                  # 스레드는 미리 할 일이 생길 때 만듦
        self.early_plan = self.early_path = self.early_output = None
        self.reuse = self.reused = None
        self.tree_path = None                                                                                            # 트리를 만들다 만 경우 다시 호출하지 않을 규정 경로
        self.tree_submit = False                                                                                          # 후보 트리의 답만 제출한 차례인지
        self.said, self.before_said = "", {}                                                                              # 이번 차례에 직접 쓴 말의 원문, 그 말을 더하기 전의 답
        self.clicked_only = False
        self.marks = {}

    # ==============================================================
    # 그래프 실행
    # 질문과 검색 전용 여부를 초기 State로 전달한 뒤 최종 State와 토큰 집계를 반환
    # 현재 technique는 Graph 실행 설정에 전달하지 않는다.
    # 고급 RAG 기법은 새 검색 계층에 연결되지 않아 읽지 않으며, Controller 와 호출 시그니처를 맞추려고 유지한다.
    # reuse 는 이어서 답하는 차례에 화면이 넘기는 앞 차례의 근거 검색·그래프 결과이고, progress 는 진행 단계를 받을 함수다.
    # 노드는 stream 으로 하나씩 돌려 노드 사이마다 progress 를 부른다(호출한 스레드에서 부르므로 화면을 바로 고칠 수 있다).
    # 끝날 때 이번 차례의 근거 검색·그래프 결과를 search_reuse 로 덧붙인다(차단·범위 밖이면 None).
    # ==============================================================
    def run(self, question: str, search_only: bool = False, technique: str | None = None,
            choices: ChoiceAnswers | None = None, reuse: SearchReuse | None = None,
            progress: Callable[[str], None] | None = None) -> TradeState:
        self.reset_early()
        self.reuse, self.progress = reuse, progress                                                                       # 앞 차례 결과와 진행 알림 함수
        self.clicked_only = bool(choices) and not (choices or {}).get("said")                                             # 화면에서 고른 답만 더했는지(입력창에 쓴 말 없음)

        if choices and choices.get("said"):                                                                               # 입력창에 직접 쓴 말이 있으면 사실·질문·모름으로 나눔 (모델 1번)
            self.announce("said")
            self.said, self.before_said = choices["said"], tidy_choices(choices)                                          # 입력 검사에 쓸 원문과, 막혔을 때 되돌릴 사실
            choices = with_said(self.planner.client, choices)
            self.note((f"사실 {len(choices.get('turn_facts') or [])}개 · 질문 {len(choices.get('turn_questions') or [])}개 · "  # 나눈 결과 개수를 입력 말 나누기 단계에 붙임
                       f"모름 {len(choices.get('turn_unknowns') or [])}개", "gray"))
        choices = tidy_choices(choices) if choices else {}                                                                # 같은 답 한 번·반대 답 정리·최근 상한

        if choices:                                                                                                       # 이어서 답하는 차례면 무엇이 붙었는지 한 줄 (PC 로그로 입력창 말 나누기가 돌았는지 확인)
            logger.info("이어서 답하기: 쌓인 사실 %d · 이번 차례 사실 %d · 물은 것 %d · 모르는 것 %d · 류 맞다 %d · 류 아니다 %d",
                        len(choices["facts"]), len(choices.get("turn_facts") or []), len(choices.get("turn_questions") or []),
                        len(choices.get("turn_unknowns") or []), len(choices["confirmed_chapters"]), len(choices["rejected_chapters"]))
        self.tree_submit = bool(((choices.get("case") or {}).get("tree") or {}).get("selected"))   # 고른 번호의 검토 차례 (다시 검색하지 않음)
        question = question_with_facts(question, choices)                                                                 # 사용자가 답한 사실은 질문 뒤에 붙여 질문에 적힌 사실로 읽힘
        compile_started = perf_counter()                                                                                  # StateGraph 조립·compile 시간 측정 시작
        graph: CompiledStateGraph = self.build()                                                                          # 요청마다 새로 조립해 compile(재사용하지 않음)
        add_stage("compile", perf_counter() - compile_started)                                                            # compile 시간(workflow 단계 시간 안에 포함됨)
        state: TradeState = {}                                                                                            # 마지막 노드까지 돈 State (stream 의 values)
        self.announce("input_guard")

        try:
            for mode, chunk in graph.stream({"question": question, "search_only": search_only, "choices": choices},       # 시작 State에는 외부 입력만 넣음
                                            config={"callbacks": [self.usage], "recursion_limit": RECURSION_LIMIT},       # callback과 최종 순환 상한을 실행 설정으로 전달
                                            stream_mode=["updates", "values"]):                                           # 노드가 끝날 때마다 바뀐 값과 전체 State 를 받음
                if mode == "values":
                    state = chunk                                                                                         # 마지막 values 가 invoke 의 반환값과 같음
                    continue                                                                                              # values 는 State 만 갱신하고 다음 조각으로
                for node, update in chunk.items():                                                                        # 끝난 노드의 결과를 그 단계 줄에 붙임
                    if node != "supervisor" and isinstance(update, dict):                                                 # Agent·가드레일 노드가 끝났으면
                        self.note(step_result(node, update, state))                                                       # State 값으로 만든 결과 한 줄을 화면에
                if next_agent := (chunk.get("supervisor") or {}).get("next_agent"):                                       # Supervisor 가 다음 Agent 를 고르면 화면에 알림
                    self.announce("output_guard" if next_agent == "finish" else next_agent)
        finally:
            self.finish_early()                                                                                           # 쓰지 않고 남은 미리 한 일을 기다려 정리
        hidden = state.get("status") == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"                       # 차단·범위 밖이면 다음 차례에 넘기지 않음
        return {**state, "llm_usage": self.usage.totals, "search_reuse": None if hidden else self.reused}                 # **state 복사 뒤 사용량과 다음 차례에 넘길 검색 결과를 덧붙임

    # ==============================================================
    # 화면에 지금 도는 단계를 알림 (화면 함수가 실패해도 답변 처리는 계속)
    # ==============================================================
    def announce(self, step: str) -> None:
        if self.progress is None or step not in STEP_LABELS:
            return
        try:
            self.progress(STEP_LABELS[step])
        except Exception as error:
            logger.warning("진행 단계 표시 실패: %s", type(error).__name__)                                                       # 표시만 실패한 것이라 요청은 그대로 진행

    # ==============================================================
    # 방금 끝난 단계에 결과 한 줄을 붙임 (화면 함수에 note 가 있을 때만, 실패해도 처리는 계속)
    # ==============================================================
    def note(self, result: tuple[str, str] | None) -> None:
        if result is None or not callable(getattr(self.progress, "note", None)):                                          # 붙일 결과가 없거나 결과 줄을 받지 못하는 화면이면
            return                                                                                                        # 아무것도 하지 않음
        try:
            self.progress.note(*result)                                                                                   # 화면 함수에 (문구, 색) 전달
        except Exception as error:                                                                                        # 화면 쪽 실패는
            logger.warning("진행 결과 표시 실패: %s", type(error).__name__)                                                       # 예외 종류만 남기고 처리는 계속

    # ==============================================================
    # 서로 기다릴 필요가 없는 일을 다른 스레드에서 미리 시작 (같은 요청의 성능 기록·Trace 컨텍스트를 그대로 넘김)
    # 반환한 Future 의 result() 가 결과를 기다리고, 일에서 난 예외를 그대로 다시 던진다.
    # ==============================================================
    def start_early(self, work: Callable[..., object], *args: object) -> Future:
        if self.pool is None:                                                                                             # 처음 미리 할 일이 생길 때 스레드를 만듦
            self.pool = ThreadPoolExecutor(max_workers=EARLY_WORKERS, thread_name_prefix="trade-early")
        future: Future = self.pool.submit(copy_context().run, work, *args)                                                # 요청 ID·성능 기록·Trace 를 작업 스레드에 전달
        self.early.append(future)
        return future

    # ==============================================================
    # 요청이 끝날 때 미리 시작한 일을 모두 기다리고 스레드를 닫는다
    # 앞 검사에 걸리거나 답을 다시 써서 쓰지 않은 일도 끝까지 기다려, 요청이 끝난 뒤 성능 기록이 바뀌지 않게 한다.
    # 쓰지 않은 일의 실패는 답변에 영향이 없으므로 종류만 기록한다(쓴 일의 실패는 그 노드에서 이미 예외로 올라갔다).
    # ==============================================================
    def finish_early(self) -> None:
        for future in self.early:
            try:
                future.result()
            except Exception as error:
                logger.info("미리 시작한 일의 실패(결과를 쓰지 않았거나 이미 알림): %s", type(error).__name__)

        if self.pool is not None:
            self.pool.shutdown(wait=True)
        self.pool, self.early = None, []
        self.early_plan = self.early_path = self.early_output = None                                                      # 다음 run 에 남지 않게 비움 (search_reuse 로 넘길 reused 는 남김)

    # ==============================================================
    # Graph Agent를 포함한 노드를 등록하고 Edge를 연결해 실행 가능한 StateGraph를 컴파일
    # 입력 검사 결과가 종료 상태면 END, 통과하면 Supervisor로 보낸다.
    # 각 Agent는 Supervisor로 되돌아가며 다음 배정은 현재 State의 next_agent로 선택한다.
    # region Graph Agent를 포함한 노드를 등록하고 Edge를 연결해 실행 가능한 StateGraph를 컴파일
    # 컴파일은 구조를 준비하고 실제 호출은 run의 invoke에서 시작한다. Supervisor의 12회 배정 상한과 별도로 LangGraph 호출에 순환 상한을 준다.
    # endregion
    # ==============================================================
    def build(self) -> CompiledStateGraph:
        builder: StateGraph = StateGraph(TradeState)                                                                      # 공유 채널 정의를 사용해 StateGraph를 초기화
        builder.add_node("input_guard", self.input_guard_node)                                                            # 질문·문서 정책을 검사하는 첫 Node 등록
        builder.add_node("supervisor", self.supervisor_node)                                                              # State를 읽어 다음 Agent를 고르는 규칙 기반 Node 등록
        agents: dict[str, AgentWork] = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "graph_agent": self.graph_work,
                                        "rule_agent": self.rule_work,
                                        "data_agent": self.data_work,
                                        "answer_agent": self.answer_work, "verification_agent": self.verification_work}   # 이름과 각 업무 Node 함수 대응
        for name, work in agents.items():                                                                                 # 등록 사전의 각 키와 실행 함수를 순회해 Agent Node를 구성
            builder.add_node(name, self.agent_node(name, work))                                                           # 배정 사유·실행 시간·허용 State 갱신 검사 래퍼를 연결
            builder.add_edge(name, "supervisor")                                                                          # Agent 작업이 상태를 반환하면 항상 Supervisor가 다음 단계 결정
        builder.add_node("output_guard", self.output_guard_node)                                                          # 검증 통과 답변의 출력 안전성을 확인하는 Node 등록
        builder.add_edge(START, "input_guard")                                                                            # LangGraph 시작점을 사용자 질문 안전 검사로 연결
        builder.add_conditional_edges("input_guard", self.after_input, ["supervisor", END])                               # 종료 상태면 END, 통과 질문이면 Supervisor로 분기
        builder.add_conditional_edges("supervisor", self.after_supervisor, [*agents, "output_guard"])                     # *로 Agent 이름 목록을 펼치고 종료 경로인 출력 검사도 허용
        builder.add_edge("output_guard", END)                                                                             # 최종 출력 검사 뒤 그래프 실행 종료
        return builder.compile()                                                                                          # 정의한 노드와 연결을 실행 가능한 객체로 생성

    # ==============================================================
    # 입력 검사 결과를 보고 Supervisor 또는 END로 보내는 조건부 Edge 함수
    # ==============================================================
    def after_input(self, state: TradeState) -> str:
        return END if state.get("status") else "supervisor"                                                               # 이미 BLOCKED·WITHHELD이면 추가 Agent를 실행하지 않음

    # ==============================================================
    # Supervisor가 고른 next_agent를 LangGraph Edge 이름으로 변환
    # ==============================================================
    def after_supervisor(self, state: TradeState) -> str:
        return "output_guard" if state["next_agent"] == "finish" else state["next_agent"]                                 # finish는 응답 검사 Node 이름으로 치환

    # ==============================================================
    # Agent 실행 공통 처리: 선언한 State 만 쓰는지 확인하고 배정 사유·변경 항목·시간을 기록
    # Agent 업무를 요청 Trace의 하위 관측과 State 계약 검사로 감쌈
    # 바깥 함수의 name·work와 self를 기억하는 중첩 함수가 실제로 호출된다.
    # ==============================================================
    def agent_node(self, name: str, work: AgentWork) -> AgentNode:

        # ==============================================================
        # 업무 결과와 배정 사유·실행 시간·갱신 키를 State와 현재 관측에 기록
        # AGENT_STATE의 읽기 키는 문서화 계약이며 쓰기 키만 검사한다.
        # 그래프 Agent에는 탐색 이름·시작 연번·반환 경로 건수·Oracle 근거 ID를 추가한다.
        # ==============================================================
        @traced(name, as_type="agent")
        def run(state: TradeState) -> TradeState:
            self.stage = name                                                                                             # 실패 로깅에서 현재 Agent 이름을 식별
            started = perf_counter()                                                                                      # Agent 실행 시간 시작점
            update: TradeState = work(state)                                                                              # 주입된 Agent 업무 함수가 새 State 조각을 반환
            if undeclared := set(update) - set(AGENT_STATE[name][1]):                                                     # :=는 차집합을 저장한 결과가 비어 있지 않은지 함께 검사
                raise RuntimeError(f"{name} 가 선언하지 않은 State 를 썼습니다: {sorted(undeclared)}")                                # 차집합에 금지된 갱신 키가 있으면 즉시 실패
            entry: AgentLogEntry = {"agent": name, "reason": state.get("route_reason"), "wrote": sorted(update),
                                    "seconds": round(perf_counter() - started, 3)}                                        # 추적에 남길 배정 이유·작성 키·경과 시간
            if found := update.get("evidence", update.get("tariffs")):                                                    # evidence 키가 없을 때만 tariffs를 대신 조회
                entry["document_ids"] = [doc["id"] for doc in found]                                                      # 결과에 근거 문서가 있으면 식별자만 기록
            if "graph" in update:                                                                                         # 원문 없이 상태·건수·근거 ID 만 남긴다
                entry |= {"graph_status": update["graph"]["status"], "traversals": state["plan"]["graph"],                # 탐색 상태·계획된 종류·시작 연번을 추적 항목에 추가
                          "start_entries": update["graph"]["start_entries"],
                          "paths": {step["name"]: len(step["paths"]) for step in update["graph"]["traversals"]},
                          "document_ids": [doc["id"] for doc in update["graph_documents"]]}
            if "verification" in update:
                entry["verdict"] = update["verification"]["verdict"]                                                      # 판정 본문 대신 판정 코드만 기록
            entry |= self.marks.pop(name, {})                                                                             # 미리 시작한 결과(early)·앞 차례 결과(reused)를 썼는지
            note_span(entry)                                                              # 현재 Agent 관측에 구조화한 실행 기록을 부착

            if analysis := update.get("analysis"):
                mlflow_trace.note(intents=analysis.get("intents"), topics=analysis.get("topics"), hs_codes=analysis.get("hs_codes"))
            if tree := (update.get("classification") or {}).get("tree"):
                mlflow_trace.note(tree_nodes=len(tree["nodes"]), tree_headings=[node["code"] for node in tree["nodes"] if len(node["code"]) == 4])
            return {**update, "steps": [name], "agent_log": [entry]}                                                      # 업무 결과에 실행 순서와 로그 항목을 병합
        return run                                                                                                        # decorator가 적용된 실행 함수를 LangGraph에 돌려줌

    # ==============================================================
    # 질문 Guardrails를 실행하고 범위 밖 질문의 종료 답변을 준비
    # 입력 검사와 기다릴 필요가 없는 질문 분석·계획(Planner 의 첫 계획)을 미리 시작한다.
    # 분석 결과는 검사를 통과해 Planner 가 배정될 때만 쓰고, 검사에 걸리면 버린다(모델 호출 1번은 이미 쓴 것).
    # ==============================================================
    @traced("input_guard", as_type="chain")
    def input_guard_node(self, state: TradeState) -> TradeState:
        self.stage = "input_guard"                                                                                        # 오류 로그의 현재 처리 노드
        self.early_plan = self.start_early(self.planner.plan, state["question"], *self.known_analysis())                                          # 질문 분석은 입력 검사와 같은 질문만 읽는다
        checked: str = state["question"] + (f"\n\n[직접 입력 원문]\n{self.said}" if self.said else "")                          # 직접 쓴 말은 나누기 전 원문도 검사
        result = self.guard.check_input(checked)                                                                          # 사용자 입력을 안전성·업무 범위 검사에 전달
        if result.get("withheld_reason") == "out_of_scope" and self.asks_about_goods():                 # 안전 검사는 통과했고 주제만 벗어났다고 본 경우
            logger.info("Guardrails: 주제 검사는 업무 밖으로 봤지만 질문 분석이 업무 질문으로 보아 계속함")
            result = {}
        if result.get("withheld_reason") == "out_of_scope":
            result["answer"] = OUT_OF_SCOPE_ANSWER                                                                        # 범위 밖이면 고정 안내문을 결과에 추가
        if result and self.said:                                                                                          # 막힌 말은 확인된 사실에 쌓지 않고 앞 차례의 사실로 되돌림
            result["choices"] = self.before_said
        return {**result, "steps": ["input_guard"]}                                                                       # 변경 결과에 첫 Node 실행 기록을 덧붙임

    # ==============================================================
    # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
    # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> TradeState:
        self.stage = "supervisor"                                                                                         # 오류 로그에서 현재 실행 노드를 구분
        update: SupervisorUpdate = supervisor.decide(state)                                                               # 규칙 기반 Supervisor가 다음 Agent와 이유를 결정
        update["supervisor_steps"] = state.get("supervisor_steps", 0) + 1                                                 # 이번 배정 한 번을 기존 횟수에 더함
        if update.pop("assemble", False):                                                                                 # Supervisor가 종료·답변 전에 근거 묶기를 요청했는지 확인
            update |= self.assemble(state)                                                                                # 조립 플래그는 제거하고 근거·안내를 결과 dict에 병합
        if update["next_agent"] == "finish" and update.get("status", state.get("status")) in ("WITHHELD", "BLOCKED"):     # 근거 부족·차단 종료에는 생성 답변 대신 사유별 문구 사용
            update["answer"] = self.closing_answer({**state, **update})                                                   # 종료 답변은 기존 State 뒤에 최신 변경값을 덮어 계산
        note_span({
            "step": update["supervisor_steps"], "next_agent": update["next_agent"], "reason": update["route_reason"],
            "recovery": update.get("recovery"), "status": update.get("status")})                                          # 원문 없이 배정·복구 상태만 trace에 기록
        logger.info("Supervisor: step=%d next=%s (%s)", update["supervisor_steps"], update["next_agent"],
                    update["route_reason"])                                                                               # 터미널에서도 같은 배정 이유를 확인
        return update                                                                                                     # 다음 Node 선택과 State 갱신을 LangGraph에 전달

    # ==============================================================
    # Oracle 사례·규정, 그래프가 찾아 Oracle에서 다시 읽은 사례, 정형 세율을 합침
    # 문서 ID가 중복되면 dict에서 같은 키에 나중 값이 들어간다. 합친 근거에 적용할 사용 안내도 계산한다.
    # ==============================================================
    def assemble(self, state: TradeState) -> TradeState:
        found: list[EvidenceDocument] = [*(state.get("evidence") or []), *(state.get("graph_documents") or []),           # * 언패킹으로 검색·그래프 재조회·세율 목록을 하나의 입력으로 펼침
                                         *(state.get("tariffs") or [])]
        documents: list[EvidenceDocument] = list({doc["id"]: doc for doc in found}.values())                              # 검색·그래프·정형 조회에서 같은 ID의 근거를 중복 표시하지 않음
        notices: list[str] = self.search.policy.usage_notices(documents)                                                  # 해당 근거 원천의 이용 조건 안내 생성
        if state.get("hs_candidates") or state.get("code_names"):                                                         # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                  # HS 자료의 기준 판본 안내 추가
        restrictions: list[DataRestriction] = [item for item in state.get("restrictions") or []                           # 관세 영역이 특정된 제한만 보존
                                               if item.get("territory")]
        if state["plan"]["search"]:
            restrictions += self.search.data_restrictions()                                                               # 검색 계획이 있는 요청에 현재 자료 제한도 포함
        return {"documents": documents, "usage_notices": notices, "restrictions": restrictions}                           # 답변·화면에서 공통 사용하는 State 조각

    # ==============================================================
    # 범위·정책·근거 사유에 맞는 고정 보류 답변을 구성
    # ==============================================================
    def closing_answer(self, state: TradeState) -> str:
        if state.get("status") == "BLOCKED":
            return BLOCKED_ANSWER                                                                                         # 안전 검사 차단은 정책상 고정 문구 사용
        reason = state.get("withheld_reason")                                                                             # 세부 보류 원인을 다음 분기에서 선택
        if reason == "out_of_scope":
            return OUT_OF_SCOPE_ANSWER                                                                                    # 업무 범위 밖은 검색 불가 안내
        if reason == "step_limit":
            return STEP_LIMIT_ANSWER                                                                                      # 최대 단계 초과는 순환 방지 안내
        messages: list[str] = [item["message"] for item in state.get("restrictions") or []]                               # 제한 객체에서 사용자 안내 문장만 추출
        details: list[str] = [*messages, *(state.get("gaps") or [])]                                                      # 제한 안내와 검색 누락 목록을 한 리스트로 병합
        head = POLICY_WITHHELD_ANSWER if reason == "policy_restricted" else WITHHELD_ANSWER                               # 정책 보류와 근거 부족의 첫 문구 구분
        return "\n".join([head, *(f"- {text}" for text in details)])                                                      # 여러 안내 문장을 줄바꿈된 답변으로 반환

    # ==============================================================
    # Agent 별 작업
    # ==============================================================
    # 첫 계획은 입력 검사와 함께 미리 시작한 결과를 쓴다(없으면 여기서 만듦). 같은 질문이라 결과도 같다.
    # 계획에 규정 단계가 있으면 근거 검색·그래프를 기다리지 않고 규정 단계(류 → 주 → 호)를 바로 시작한다.
    # 규정 단계는 질문·분석·사용자 답만 읽고 검색 결과는 읽지 않으므로 순서를 바꿔도 결과가 같다.
    # ==============================================================
    def plan_work(self, state: TradeState) -> TradeState:
        if state.get("replan"):
            return {"plan": self.planner.replan(state["question"], state["plan"], state["previous_problems"]),
                    "replan": False}                                                                                      # 기존 계획·실패 이유를 넘기고 다음 Supervisor용 표시를 초기화
        early, self.early_plan = self.early_plan, None                                                                    # 미리 시작한 분석은 한 번만 쓴다
        result: TradeState = early.result() if early else self.planner.plan(state["question"], *self.known_analysis())                            # 첫 실행은 질문만 전달해 새 계획을 생성
        result = {**result, "analysis": keep_goods(result["analysis"], state.get("choices"))}  # 다시 찾기에서는 앞 트리의 물품 이름을 유지
        self.marks["planner"] = {"early": True} if early else {}
        plan: SearchPlan | None = result.get("plan")

        if plan and plan.get("rule_navigation") and state.get("rule_path") is None and not self.tree_submit:                                       # 규정 단계를 근거 검색과 함께 시작
            analysis: QuestionAnalysis = QuestionAnalysis(**result["analysis"])
            navigator: RuleNavigator = self.navigator(state, analysis)
            self.early_path = (navigator, self.start_early(navigator.navigate, state["question"], analysis, state.get("choices"),
                                                           self.tree_again(state, analysis)))
        return result

    def asks_about_goods(self) -> bool:
        """함께 시작한 질문 분석이 업무 질문으로 봤는지. 분석이 실패했거나 의도를 고르지 못했으면 주제 검사를 그대로 따름."""
        try:
            analysis: dict = self.early_plan.result()["analysis"]
        except Exception:
            return False
        return bool(analysis.get("intents")) and analysis["in_scope"]

    def known_analysis(self) -> tuple:
        """후보 트리 답 제출이면 앞 차례의 질문 분석 (모델을 다시 부르지 않음)."""
        return (self.reuse["analysis"],) if self.tree_submit and self.reuse and self.reuse.get("analysis") else ()

    def tree_again(self, state: TradeState, analysis: QuestionAnalysis) -> bool:
        """이어진 상담에서 트리를 다시 만드는 차례인지. 이때는 앞에서 고른 류·호에 묶이지 않고 새 사실로 처음부터 다시 찾음."""
        return self.tree_usable(state, analysis) and bool((state.get("choices") or {}).get("case"))

    def tree_usable(self, state: TradeState, analysis: QuestionAnalysis) -> bool:
        """의사결정 트리 상담을 쓸 수 있는 물품인지 (세트·결합·비교·검색 전용은 자동 단계 판단)."""
        return (judge(analysis)["kind"] not in (*WHOLE_KINDS, "insufficient")
                and len(analysis.compare_targets) <= 1 and not state.get("search_only"))

    # ==============================================================
    # 규정 단계가 쓰는 탐색 객체 (요청이 쓰는 품명 행·청크 색인과 모델 Client)
    # ==============================================================
    def navigator(self, state: TradeState | None = None, analysis: QuestionAnalysis | None = None) -> RuleNavigator:
        corpus = self.search.corpus                                                                                       # 요청이 쓰는 품명 행·청크 색인
        arguments = (self.search.client, corpus.headings, corpus.chunks, lambda query: corpus.search_headings(query, HS_NAME_TOP_K))

        if analysis is not None and self.tree_usable(state, analysis):                                                    # 호 고르기와 질문 트리를 한 번에
            return TreeRuleNavigator(*arguments, self.guard.check_documents, lambda query: similar_cases(self.search, query))
        return RuleNavigator(*arguments)                                                                                  # 모델 실패 때 쓸 품명 검색(질문 → HS6 목록)

    # ==============================================================
    # 이어서 답하는 차례에 앞 차례의 근거 검색(retrieval)·그래프(graph) 결과를 다시 쓸 수 있으면 그 결과를 돌려준다
    # 다시 쓰는 조건: 이번 요청의 첫 검색(재검색 아님)이고 reuse_blocker 가 막지 않을 때. 아니면 None 이라 처음부터 다시 찾는다.
    # ==============================================================
    def reusable(self, state: TradeState, part: str) -> dict | None:
        reuse: SearchReuse | None = self.reuse                                                                            # 화면이 넘긴 앞 차례 결과

        if not reuse or reuse.get(part) is None or state.get("recovery"):                                                 # 앞 결과가 없거나 이번 요청의 재검색
            return None
        reason: str = reuse_blocker(reuse, self.search.policy.signature, state["plan"], state["analysis"],
                                    self.clicked_only)                                                                    # 다시 쓰지 않는 이유 (없으면 빈 문자열)

        if reason:
            logger.info("앞 차례 %s 결과를 쓰지 않고 다시 찾음: %s", part, reason)
            return None
        logger.info("앞 차례 %s 결과를 다시 씀 (같은 물품)", part)
        self.marks[f"{part}_agent"] = {"reused": True}
        return reuse[part]

    # ==============================================================
    # Planner 검색 범위를 Retrieval Service에 전달해 사례·규정 근거 조회
    # 이어서 답하는 차례에 같은 물품이면 앞 차례의 검색 결과를 그대로 쓴다.
    # 새로 찾은 결과는 다음 차례가 다시 쓸 수 있게 보관한다(search_reuse).
    # ==============================================================
    def retrieval_work(self, state: TradeState) -> TradeState:
        plan: SearchPlan = state["plan"]                                                                                  # 복구 계획일 수 있으므로 최신 계획 사용

        if (carried := self.reusable(state, "retrieval")) is not None:                                                    # 앞 차례와 같은 물품
            self.reused = self.reuse                                                                                      # 다음 차례에도 처음 검색한 차례의 결과와 분석을 넘김
            return dict(carried)
        found: TradeState = self.search.find_evidence(state["question"], QuestionAnalysis(**state["analysis"]), plan["queries"],
                                                      plan["rule_first"], plan["wider"], plan["targets"])                 # **는 분석 dict 키를 QuestionAnalysis 생성자 인자로 전달
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])
        if notice := missing_decision_notice(analysis.entry_numbers, found["evidence"]):
            found["gaps"] = [*(state.get("gaps") or []), notice]                                                       # 답변이 없는 원문을 채우지 않게 알림
        self.reused = {"signature": self.search.policy.signature, "analysis": state["analysis"],
                       "plan": {key: plan.get(key) for key in REUSE_PLAN_KEYS}, "retrieval": dict(found), "graph": None}
        return found

    # ==============================================================
    # 계획의 그래프 탐색 이름과 Oracle 결정 근거를 Graph Search Service에 전달
    # 반환하는 graph는 상태·관계 경로, graph_documents는 그래프가 찾아 Oracle에서 읽은 추가 근거다.
    # 실패·정책 제한은 각각의 안내를 gaps에 남긴다. DONE에 경로가 없어도 처리된 상태이므로 같은 배정에서 반복 호출하지 않는다.
    # ==============================================================
    def graph_work(self, state: TradeState) -> TradeState:
        if (carried := self.reusable(state, "graph")) is not None:                                                        # 앞 차례와 같은 물품이면 그 탐색 결과를 씀
            return {"graph": carried["graph"], "graph_documents": carried["graph_documents"],
                    "code_names": {**(state.get("code_names") or {}), **carried["code_names"]},
                    "gaps": [*(state.get("gaps") or []), *carried["gaps"]]}                                               # 앞 단계 품명·미확인 사유에 그래프 몫만 더함
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict를 **로 펼쳐 검증된 Pydantic 객체로 복원
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                     # 규정 문서는 빼고 결정 사례만 선택
        found: GraphSearchResult = self.graph.explore(state["question"], analysis, cases, state["plan"]["graph"],         # 현재 정책으로 탐색 원천을 제한하고 허용되는 Oracle 원문만 확보
                                                      self.search.policy)
        added: list[str] = []                                                                                             # 그래프가 더하는 미확인 사유

        if found["graph"]["status"] == "FAILED":
            added.append("그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했습니다.")                                                            # 기술 실패는 정책 제한과 별도로 관계를 찾지 못한 이유로 기록
        elif found["graph"]["status"] == "RESTRICTED":
            added.append("데이터 사용 정책에 따라 그래프 탐색을 하지 않았습니다.")                                                               # 실패와 구별하여 정책상 의도적으로 생략한 이유를 누락 목록에 기록
        names: dict[str, str] = self.search.code_names(found["graph_documents"])                                          # 그래프에서 추가로 읽은 사례의 코드 품명

        if self.reused is not None and found["graph"]["status"] == "DONE":                                                # 끝까지 탐색한 결과만 다음 차례에 넘김 (실패는 다시 시도)
            self.reused = {**self.reused, "graph": {"graph": found["graph"], "graph_documents": found["graph_documents"],
                                                    "code_names": names, "gaps": added}}
        elif self.reused is not None:                                                                                     # 실패·제한이면 다음 차례는 검색부터 다시
            self.reused = None
        return {**found, "code_names": {**(state.get("code_names") or {}), **names},                                      # 기존 품명 맵에 그래프에서 추가로 읽은 사례의 코드 품명을 반영
                "gaps": [*(state.get("gaps") or []), *added]}                                                             # Graph 상태·원문·품명·미확인 사유를 State 갱신값으로 반환

    # ==============================================================
    # 규정 단계: 류 → 부·류의 주 → 호로 후보 호를 좁히고 갈림 질문을 만든 뒤
    # 그 호 아래 번호와 사례 결정 번호에서 HS 후보를 고르고 근거 등급(검증 전)을 붙인다.
    # 재검색으로 후보·근거가 지워진 뒤에는 앞의 경로를 다시 쓰고 후보·주 근거만 새로 만든다(규정 단계 모델 호출 없음).
    # 류 → 주 → 호 경로는 Planner 가 근거 검색과 함께 미리 시작한 결과를 기다려 쓴다(없으면 여기서 만듦).
    # ==============================================================
    def rule_work(self, state: TradeState) -> TradeState:
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict를 검증된 모델로 복원
        evidence: list = state.get("evidence") or []                                                                      # 근거 검색 결과(사례·규정)
        cases: list[CaseDocument] = [doc for doc in evidence if doc["kind"] == "case"]                                    # 후보 풀에 붙일 결정 사례
        corpus = self.search.corpus                                                                                       # 요청이 쓰는 품명 행·청크 색인
        early, self.early_path = self.early_path, None                                                                    # 미리 시작한 규정 단계는 한 번만 쓴다
        navigator: RuleNavigator = early[0] if early else self.navigator(state, analysis)                                                # 미리 시작했으면 그 탐색 객체(모델 호출 수 포함)
        path: RulePath | None = state.get("rule_path")                                                                    # 재검색이면 앞의 경로

        if state.get("rule_path") is None:                                                  # 후보 트리 상담
            self.tree_path = None
            if (update := self.tree_work(state, analysis, navigator, early)) is not None:
                return update

        if path is None:
            path = self.tree_path or (early[1].result() if early else navigator.navigate(state["question"], analysis, state.get("choices")))  # 질문·분석·사용자 답 → 류·호·갈림 질문
            self.marks["rule_agent"] = {"early": True} if early else {}
        judgment = judge(analysis)                                                                                        # 확정 상태(등급 판정에 씀)
        choices: ChoiceAnswers = state.get("choices") or {}
        as_of: str | None = (state.get("reference") or {}).get("evaluated_date")

        # 소호 고르기: 규정 호 아래 번호에서 고르고, 고른 답과 어긋나는 후보를 뺀 뒤 근거 등급을 붙임
        def select_sixes(rule_path: RulePath) -> SixStep:
            step: SixStep = self.search.select_sixes(state["question"], analysis, cases, rule_path, choices)
            rows = drop_contradicted(step.rows, choices, rule_path)
            step.rows = grade_candidates(rows, cases, judgment, set(corpus.heading_by_code))
            return step
        stages: ClassificationStageService = ClassificationStageService(
            self.search.client, corpus.headings, lambda codes: self.search.repository.heading_sixes(self.search.policy, codes, as_of),
            lambda codes: self.search.repository.national_codes(self.search.policy, codes, as_of))
        staged: StageResult = stages.run(state["question"], analysis, judgment, choices, path, select_sixes,
                                         lambda: navigator.navigate(state["question"], analysis, choices, fresh=True), cases)
        path, candidates = staged.path, staged.rows
        notes: list[RuleDocument] = self.note_documents(evidence, path, navigator)                                        # 답변 근거로 덧붙일 부·류의 주 원문
        logger.info("Agent rule_agent: %s", {"chapters": [f"{row['chapter']}:{row['status']}" for row in path["chapters"]],
                                             "headings": [row["heading"] for row in path["headings"]], "questions": len(path["questions"]),
                                             "answered_facts": len(path["answered_facts"]), "llm_calls": navigator.calls,
                                             "reused": "rule_path" in state and state["rule_path"] is not None,
                                             "fallback": path["fallback"], "candidates": [item["hs6"] for item in candidates]})
        return {"rule_path": path, "hs_candidates": candidates, "evidence": [*evidence, *notes],
                "badge": answer_badge(candidates, judgment), "branch_points": branch_points(candidates, path),
                "classification": staged.case, "code_lists": {"sixes": staged.sixes, "nationals": staged.nationals}}

    # ==============================================================
    # 후보 트리 상담. 답만 제출한 차례는 저장한 트리에 코드로 적용하고(모델·DB 호출 없음),
    # 최초 상담이거나 트리로 풀 수 없으면 규정 검토 뒤 트리를 새로 만든다. 트리를 쓸 수 없는 물품이면 None (자동 단계 판단. 고르는 화면 없이 결과와 더 필요한 사실을 글로 알림)
    # ==============================================================
    def tree_work(self, state: TradeState, analysis: QuestionAnalysis, navigator: RuleNavigator, early: tuple | None) -> dict | None:
        choices: ChoiceAnswers = state.get("choices") or {}
        before: dict = choices.get("case") or {}
        judgment = judge(analysis)
        can_ask: bool = before.get("turn", 0) < RULE_MAX_FOLLOWUPS

        if not self.tree_usable(state, analysis):
            return None                                                                                                   # 세트·결합·비교·검색 전용은 자동 단계 판단
        reason: str = "최초 상담" if not before else "트리 없음"
        reviewed: dict | None = None                                      # 새 사실로 다시 검토한 결과 (트리를 다시 만들지 못하면 이것을 보여 줌)

        if self.tree_submit:                                                                                              # 고른 번호만 검토
            reviewed = self.review_selection(state, analysis, judgment, before, navigator)

            if not can_ask or not is_follow_up(choices) or not needs_new_tree(reviewed.get("classification")):
                return reviewed
            reason = "이어서 알려 준 사실이 고른 번호와 맞지 않음"
        elif before.get("tree"):
            reason = "원하는 번호가 없어 새 사실로 다시 찾음"
        logger.info("후보 트리 구성: %s", reason)
        write("execution", "candidate_tree_search", {"reason": reason})
        path: RulePath = early[1].result() if early else navigator.navigate(state["question"], analysis, choices, fresh=bool(before))
        self.tree_path = path                                                                                             # 아래에서 트리를 못 써도 규정 검토는 다시 하지 않음

        if blocked := getattr(navigator, "blocked", None):                                                                # 모델에 보내기 전 문서 안전 검사에 걸림
            return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"], "answer": blocked["answer"]}
        if path["fallback"] or not path["headings"]:
            return reviewed
        corpus = self.search.corpus
        as_of: str | None = (state.get("reference") or {}).get("evaluated_date")
        stages = ClassificationStageService(self.search.client, corpus.headings, None, None)
        builder = StageJudge(stages, fact_source(state["question"]), analysis, judgment, choices, path, SixStep())
        builder.start_items()
        owners: dict[str, list[str]] = {item["item_id"]: list(dict.fromkeys(row["heading"] for row in path["headings"]
                                                                            if builder.owns(item, row["component"]))) for item in builder.items}
        if not all(owners.values()):                                                                                      # 호를 찾지 못한 물품이 있으면 트리 없이 판단 결과만 알림 (규정 검토는 다시 하지 않음)
            return reviewed
        headings: list[str] = list(dict.fromkeys(code for codes in owners.values() for code in codes))
        sixes: dict[str, list[dict]] = self.search.repository.heading_sixes(self.search.policy, headings, as_of)
        sixes = {code: sixes.get(code) or [{"code": six, "name": name} for six, name in stages.six_names.items() if six.startswith(code)]
                 for code in headings}
        nationals: dict[str, list[dict]] = self.search.repository.national_codes(
            self.search.policy, [row["code"] for rows in sixes.values() for row in rows], as_of)
        nodes = build_nodes(owners, stages.heading_names, sixes, nationals)
        cases: list = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        chapters: list[str] = list(dict.fromkeys(code[:2] for code in headings))
        notes: dict[str, str] = {code: "\n".join(navigator.note_text(unit) for unit in navigator.note_units(code)) for code in chapters}
        tree = checked_tree(getattr(navigator, "plan", None), builder.items, nodes, notes, fact_source(state["question"]), before.get("history"))
        case = {"turn": before.get("turn", 0) + 1, "kind": judgment["kind"], "facts": [], "unknowns": [], "evidence_codes": evidence_codes(cases),
                "items": builder.items, "questions": [], "changes": [], "carry": {"path": path | {"questions": []}, "rows": []},
                "history": [*(before.get("history") or []), *({"turn": before.get("turn", 0), **row} for row in choices.get("turn_answers") or [])]}
        case, _ = apply_picks(case, tree, {}, can_ask)

        if reviewed is not None:
            case["tree_note"] = new_tree_note(before, choices)
        return self.tree_result(state, analysis, judgment, case, path, navigator) | {"code_lists": {"sixes": sixes, "nationals": nationals}}

    # ==============================================================
    # 고른 번호 검토: 앞 차례의 트리·근거를 그대로 쓰고 모델 1번. 불일치 근거가 있을 때만 다른 후보를 더함
    # ==============================================================
    def review_selection(self, state: TradeState, analysis: QuestionAnalysis, judgment: dict, before: dict, navigator: RuleNavigator) -> dict:
        if only_asks(state.get("choices")):                               # 묻기만 한 차례: 고른 번호와 물품 설명을 그대로 둠
            return self.tree_result(state, analysis, judgment, before, before["carry"]["path"], navigator)
        tree: dict = before["tree"]
        source: str = fact_source(state["question"])
        content: str = review_content(before, tree, tree["selected"], source)
        reference: str = description_reference(before, tree["selected"], state.get("evidence"))  # 물품 설명을 쓸 때 참고할 공식 자료

        if blocked := self.guard.check_documents(f"{content}\n\n{reference}"):
            return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"], "answer": blocked["answer"]}
        review: list[dict] = checked_review(ask_review(self.search.client, content), tree, tree["selected"], source,
                                            closer_checker(self.search.client, tree, source))
        choices: ChoiceAnswers = state.get("choices") or {}
        review = with_details(self.search.client, before, source, review, reference)          # 신고서에 옮길 물품 설명
        case: dict = apply_selection(before, tree, review) | {
            "turn": before["turn"] + 1, "facts": list(choices.get("facts") or []),
            "history": [*before["history"], *({"turn": before["turn"], **row} for row in choices.get("turn_answers") or [])]}
        write("execution", "candidate_tree_review", {"verdicts": [(row["code"], row["verdict"]) for row in review]})
        return self.tree_result(state, analysis, judgment, case, before["carry"]["path"], navigator)

    def tree_result(self, state: TradeState, analysis: QuestionAnalysis, judgment: dict, case: dict, path: RulePath,
                    navigator: RuleNavigator) -> dict:
        corpus = self.search.corpus
        evidence: list = state.get("evidence") or []
        cases: list = [doc for doc in evidence if doc["kind"] == "case"]
        path = path | {"questions": []}
        rows: list[dict] = review_rows(case) if case["tree"].get("review") else candidate_rows(case)
        candidates = grade_candidates(rows, cases, judgment, set(corpus.heading_by_code))
        nodes: list[dict] = case["tree"]["nodes"]
        lists: dict = {"sixes": {}, "nationals": {}}

        for node in nodes:
            if len(node["code"]) > 4:
                group: str = "sixes" if len(node["code"]) == 6 else "nationals"
                lists[group].setdefault(node["parent"], []).append({"code": node["code"], "name": node["name"]})
            if len(node["code"]) == 6:
                lists["nationals"].setdefault(node["code"], [])                                                           # 세번이 없는 소호도 다시 조회하지 않음
        logger.info("분류 단계(후보 트리): %s", [(item["name"], item["stage"], item["status"]) for item in case["items"]])
        return {"rule_path": path, "hs_candidates": candidates, "evidence": [*evidence, *self.note_documents(evidence, path, navigator)],
                "badge": answer_badge(candidates, judgment), "branch_points": [], "classification": case, "code_lists": lists}

    # ==============================================================
    # 규정 단계가 읽은 부·류의 주를 답변 근거 문서로 덧붙인다 (단위마다 모든 청크)
    # 류의 주를 먼저(주로 제외된 류 → 고른 호의 류 순서), 그다음 부의 주를 넣는다. 단위는 RULE_NOTE_UNITS 까지이고,
    # 글자 수 합계가 RULE_NOTE_BUDGET 을 넘는 단위는 통째로 뺀다(첫 단위는 길어도 넣는다). 청크를 반만 넣지 않는다.
    # 이미 근거에 있는 청크는 빼고 글자 수에도 세지 않는다.
    # ==============================================================
    def note_documents(self, evidence: list, path: RulePath, navigator: RuleNavigator) -> list[RuleDocument]:
        known: set[str] = {doc["id"] for doc in evidence}                                                                 # 이미 근거에 있는 문서 ID
        chapters: list[str] = [row["chapter"] for row in path["chapters"] if row["note_quote"]]                           # 주 인용이 있는 류 먼저
        chapters += [row["chapter"] for row in path["headings"]]                                                          # 고른 호의 류
        ordered: list[str] = list(dict.fromkeys(chapters))                                                                # 중복 없는 류 순서
        units: list[str] = [navigator.note_units(chapter)[-1] for chapter in ordered]                                     # 류의 주 먼저
        units += [unit for chapter in ordered for unit in navigator.note_units(chapter)[:-1]]                             # 부의 주는 뒤에
        found: list[RuleDocument] = []                                                                                    # 덧붙일 규정 문서
        used: int = 0                                                                                                     # 넣은 단위 수
        length: int = 0                                                                                                   # 넣은 원문 글자 수 합계

        for unit in dict.fromkeys(unit for unit in units if navigator.note_chunks(unit)):                                 # 적재된 주만, 같은 부의 주는 한 번만
            documents = [document for chunk in navigator.note_chunks(unit)
                         if (document := self.search.rule_document(chunk))["id"] not in known]                            # 단위의 새 청크 → 규정 문서
            size: int = sum(len(document["text"]) for document in documents)                                              # 이 단위가 더할 글자 수

            if not documents:                                                                                             # 청크가 모두 이미 근거에 있음
                continue

            if used >= RULE_NOTE_UNITS or (found and length + size > RULE_NOTE_BUDGET):                                   # 단위 수·예산을 넘으면 통째로 뺌
                logger.info("규정 단계 근거에서 뺀 주: %s (%d자)", unit, size)                                                       # 뺀 단위를 요청 로그에 남김
                continue
            found += documents
            known.update(document["id"] for document in documents)
            used += 1
            length += size
        return found


    # ==============================================================
    # Planner가 지정한 HS 선택·관세율 정확 조회를 Oracle 검색 Service에 위임
    # HS 후보와 비교 대상 확인에는 Retrieval Agent의 사례를 쓴다. Graph Agent의 품명·누락 정보는 유지한다.
    # ==============================================================
    def data_work(self, state: TradeState) -> TradeState:
        plan = state["plan"]                                                                                              # Planner가 세운 검색 계획
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # dict 분석을 검증된 객체로 복원
        cases: list[CaseDocument] = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                 # 규정 문서는 빼고 결정 사례만 선택
        candidates: list[HsCandidate] = (state["hs_candidates"] if state.get("hs_candidates") is not None                 # 규정 단계가 만든 후보가 있으면 그대로 씀
                                         else self.search.hs_candidates(state["question"], analysis, cases) if plan["hs_selection"] else [])
        names: dict[str, str] = dict(state.get("code_names") or {})                                                       # 이전 단계의 코드명을 복사해 필요한 이름을 추가
        if plan["search"]:                                                                                                # 질문에 적힌 코드의 품목명
            for code in (code[:6] for code in analysis.hs_codes):
                if row := self.search.corpus.heading_by_code.get(code):                                                   # 현재 판본에서 HS6 정보를 찾았을 때만 품명 사용
                    names[code] = row["name_ko"] or row["name_en"]                                                        # 한국어 품명이 비면 원문 영문 품명 사용
        tariffs: list[TariffDocument] = []                                                                                # 조회한 관세율 근거 문서
        gaps: list[str] = []                                                                                              # 조회하지 못한 항목 안내
        if plan["tariff"]:                                                                                                # Planner가 관세 조회를 요청한 경우에만 정확 세율 조회 실행
            restricted = {item["territory"]: item for item in state.get("restrictions") or [] if item.get("territory")}   # 관세 영역별 제한 정보를 맵으로 구성
            tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted,
                                             national_picks(state.get("classification")))   # 기준일·후보·제한을 함께 전달
        update: TradeState = {"hs_candidates": candidates, "code_names": names, "tariffs": tariffs,
                              "gaps": [*(state.get("gaps") or []), *gaps]}                                                # 앞 Agent 가 남긴 항목 유지
        if plan["targets"]:                                                                                               # 비교 대상이 있을 때만 결정별 확정 근거 후보를 구성
            update["target_evidence"] = (confirm_targets(plan["targets"], candidates, cases)
                                         if plan["hs_selection"] else state.get("target_candidates") or {})               # HS 선택 여부에 따라 교차 검증하거나 검색 후보 유지
        return update

    # ==============================================================
    # 번호를 고른 뒤 이어서 물은 것에 답함: 고른 번호의 세율·수입 요건·근거만 보고 모델 1번
    # ==============================================================
    def follow_up_answer(self, state: TradeState, questions: list[str]) -> TradeState:
        case: dict = state["classification"]
        codes: list[str] = [code[:6] for code in case["tree"]["selected"].values()]
        requirements: dict | None = None

        try:
            requirements = self.search.repository.customs_confirm(codes)
        except Exception as error:                                        # 요건을 못 읽어도 나머지 자료로 답함
            logger.warning("수입 요건 조회 실패: type=%s", type(error).__name__)
        context: str = follow_context(case, (state.get("choices") or {}).get("facts") or [], state["documents"], requirements)

        if blocked := self.guard.check_documents(context):
            return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"], "answer": blocked["answer"], "grounds": context}
        answer: str = answer_follow_up(self.search.client, context, questions)
        return {"answer": answer, "grounds": context, "answer_mode": "llm", "classification": remember_answer(case, questions, answer)}

    # ==============================================================
    # 답변 생성. 근거가 새로 모였을 때만 문서 안의 지시문을 검사한다
    # 근거 자료와 Oracle 문서 ID가 연결된 그래프 관계를 답변 메시지로 구성
    # 최초 생성과 재검색 후에는 전체 근거 문자열로 문서 안전 검사를 한다. 같은 근거를 쓰는 재생성에서는 앞 판정의 문제를 추가한다.
    # 문서 검사를 통과한 뒤에만 근거를 답변 모델에 보낸다. 걸리거나 검사를 못 하면 답변 모델을 부르지 않는다.
    # ==============================================================
    def answer_work(self, state: TradeState) -> TradeState:
        if (questions := follow_questions(state.get("choices"))) and (state["classification"].get("tree") or {}).get("review"):
            return self.follow_up_answer(state, questions)
        gaps = [*(item["message"] for item in state.get("restrictions") or []), *(state.get("gaps") or [])]               # 제한·누락 안내를 답변 근거 부족 정보로 합침
        concept = state["plan"]["concept"]                                                                                # 개념 질문에는 품목번호 목록을 주지 않는다
        messages: list[BaseMessage] = self.answer.build_prompt(state["question"], state["documents"], state.get("hs_candidates") or [],
                                                               gaps, {} if concept else state.get("code_names") or {}, concept,
                                                               state.get("target_evidence"), relations_of(state.get("graph")),
                                                               judgment=judge(QuestionAnalysis(**state["analysis"])),
                                                               rule_path=state.get("rule_path"), badge=state.get("badge"),
                                                               branches=state.get("branch_points"), case=state.get("classification"))
        grounds = messages[1].content                                                                                     # 원문·관계 설명이 포함된 사용자 메시지를 문서 안전 검사와 Verification에 전달
        direct: str | None = None                                                                                         # 정형 답변이 만들어지면 그 문장

        if state["plan"].get("direct_tariff") and state.get("answer_mode") is None:                                       # 첫 시도에서만 정형 답변을 쓰고 전환한 뒤에는 다시 쓰지 않는다
            direct = direct_answer(state["analysis"], state["documents"], state["reference"]["evaluated_date"],
                                   state.get("gaps") or [], state.get("restrictions") or [])                              # 조건이 어긋나면 None 이므로 기존 모델 답변 경로

        if state.get("recovery") not in ("regenerate", "template_fallback"):                                              # 최초·재검색 결과는 자료가 달라질 수 있어 문서 검사를 실행
            blocked: GuardResult | None = self.guard.check_documents(grounds)                                             # 검사를 마치기 전에는 자료를 답변 모델에 보내지 않음 (검사 실패는 예외로 요청 중단)

            if blocked:
                return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"],
                        "answer": blocked["answer"], "grounds": grounds}                                                  # 답변 모델을 부르지 않고 차단
        elif state.get("recovery") == "regenerate":
            messages = self.answer.add_feedback(messages, state["previous_problems"])                                     # 재생성 요청에 이전 검증 문제를 추가
        answer: str = direct if direct is not None else self.answer.generate(messages)                                    # 정형 답변이 없으면 모델 답변

        if direct is not None:
            return {"answer": direct, "grounds": grounds, "answer_mode": "template"}                                      # 모델 호출 없이 정형 답변
        return {"answer": answer, "grounds": grounds, "answer_mode": "llm"}                                               # 기존 모델 답변

    # ==============================================================
    # Answer 결과를 검증하고 검증 횟수·복구 이력을 State에 추가
    # 현재 답변과 동일 근거에 대한 판정을 실행 이력에 추가
    # verification은 최신 판정이고 verification_history는 복구 전에 얻은 판정까지 누적한다.
    # 검증을 통과하면 바로 쓸 출력 안전 검사를 검증과 함께 시작한다(검증에 떨어져 답을 다시 쓰면 그 검사는 버린다).
    # ==============================================================
    def verification_work(self, state: TradeState) -> TradeState:
        self.early_output = (state["answer"], self.start_early(self.guard.check_output, state["question"], state["answer"]))  # 검사한 답변과 결과
        report: VerificationReport = self.verification.review(state)                                                      # 답변과 동일한 근거를 검증 Service에 전달
        # --------------------------------------------------------------
        # 최신 판정과 판정 이력을 구분
        # verification은 Supervisor가 다음 배정을 정할 최신 판정이다.
        # verification_history는 재검색·재생성으로 verification이 None으로 초기화돼도 이전 판정을 보존한다.
        # --------------------------------------------------------------
        report["attempts"] = len(state.get("verification_history") or []) + 1                                             # 누적 이력 길이에 현재 판정 한 번을 더함
        if state.get("recovery"):
            report |= {"recovery": state["recovery"], "first_problems": state["previous_problems"]}                       # 복구 단계와 최초 문제를 판정에 첨부
        return {"verification": report, "verification_history": [report]}                                                 # reducer가 새 판정 목록을 기존 이력에 누적

    # ==============================================================
    # 출력 검사와 안내 문구. 검증을 통과한 답변에만 적용한다
    # 근거 검증을 통과한 답변에 출력 안전 검사를 적용
    # 허용된 답변에는 자료 이용 안내와 Oracle 원문이 연결된 그래프 후보 주의사항을 붙인다.
    # ==============================================================
    @traced("output_guard", as_type="chain")
    def output_guard_node(self, state: TradeState) -> TradeState:
        self.stage = "output_guard"                                                                                       # 오류 로그에서 최종 출력 검사를 식별
        finished = {"steps": ["output_guard"]}                                                                            # 이 노드가 실행됐음을 결과에 기록

        if is_unclear(state.get("analysis")) and state.get("status") == "ANSWERED":                      # 되묻는 문장은 코드에 적힌 글이라 검사하지 않음
            return {**finished, "badge": "보류", "notices": []}
        verdict: str | None = None                                                                                        # 설명문 검증 판정 (검증이 없는 차례는 None)
        if state.get("rule_path"):                                                                                        # 검증 판정을 반영한 최종 등급(A8)과 배지
            verdict: str | None = ((state.get("verification") or {}).get("verdict") if state.get("status") == "ANSWERED"
                                   else "not_answered")                                                                   # 보류·차단이면 배지도 보류
            candidates: list[HsCandidate] = final_grades(state.get("hs_candidates") or [], verdict)
            finished |= {"hs_candidates": candidates,
                         "badge": answer_badge(candidates, judge(QuestionAnalysis(**state["analysis"])), verdict)}

        case = state.get("classification")                                                                                # 분류 단계 상태 (분류 질문이 아니면 None)

        if is_asking(case) and state.get("status") == "ANSWERED":                                                         # 중간 상담: 화면에 나갈 질문 글을 출력 검사
            blocked = self.guard.check_output(state["question"], f"{state['answer']}\n{screen_text(case['tree'])}")

            if blocked:
                return {"steps": ["output_guard"], **blocked, "classification": {**case, "tree": None}, "notices": []}
            return {"steps": ["output_guard"], "badge": "보류", "notices": state.get("usage_notices", [])}

        if case and state.get("status") != "SEARCH_ONLY":                                                                 # 검증을 통과한 답변에서만 최종 제안으로 올림
            reviewed: bool = bool((case.get("tree") or {}).get("review"))          # 검토 차례는 '맞음'인 물품만 READY (설명문 검증 없음)
            finished["classification"] = finish_case(case, state.get("status") == "ANSWERED" and (verdict == "supported" or reviewed), candidates)
            if reviewed and "badge" in finished and any(row["verdict"] != "맞음" for row in case["tree"]["review"]):
                finished["badge"] = "보류"

        if state.get("status") != "ANSWERED":
            note_span({"end_reason": state.get("route_reason")})                          # 보류·차단 사유만 trace에 남김
            return finished                                                                                               # 답변이 아닌 상태는 출력 검사·안내 생성을 하지 않음
        early, self.early_output = self.early_output, None                                                                 # 검증과 함께 시작한 출력 검사
        blocked: GuardResult = (early[1].result() if early and early[0] == state["answer"]                                # 같은 답변을 검사했으면 그 결과를 쓴다
                                else self.guard.check_output(state["question"], state["answer"]))                         # 최종 답변을 사용자에게 내보내기 전에 검사

        if blocked and "badge" in finished:                                                                               # 출력 검사에서 막힌 답에는 A 를 남기지 않고 배지는 보류
            finished |= {"hs_candidates": final_grades(finished["hs_candidates"], "output_blocked"), "badge": "보류"}
            finished["classification"] = finish_case(case, False, finished["hs_candidates"])
        if state["analysis"].get("procedure"):                                                                            # 절차 안내는 근거 문서가 없어 출처 한 줄만 붙임
            note_span({"end_reason": "output_blocked" if blocked else "procedure"})
            return {**finished, **blocked, "notices": [] if blocked else [PROCEDURE_SOURCE]}
        notices: list[str] = [] if blocked else [*state.get("usage_notices", []),
                                                 *build_notices(state["documents"], state.get("hs_candidates") or [],
                                                                state.get("reference")),
                                                 *graph_notices(state.get("graph")),
                                                 *([f"근거 등급: {GRADE_LABELS[finished['badge']]} · {GRADE_NOTES[finished['badge']]}", ADVANCE_RULING]
                                                   if "badge" in finished else [])]
        note_span({"end_reason": "output_blocked" if blocked else "answered"})            # trace에는 종료 유형만 남김
        return {**finished, **blocked, "notices": notices}                                                                # 상태 갱신값과 화면 안내를 결과에 병합
