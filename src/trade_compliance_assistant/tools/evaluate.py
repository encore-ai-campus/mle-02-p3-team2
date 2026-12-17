"""무역 업무 프로젝트의 실행 결과를 같은 문항·같은 기준으로 평가합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.evaluate                     # 계획만 출력 (API 없음)
  ... --run                                  # 답변 실행 (유료)
  ... --run --ragas                          # 정상 답변에 RAGAS Faithfulness·Answer Relevancy 추가 (유료)
  ... --scope supported --questions A01 D01  # 일부 문항만
  ... --run --ragas --budget 0.7             # 누적 추정 비용이 예산을 넘을 것 같으면 중단

문항과 정답은 docs/QUESTION_SET.json 의 값을 그대로 씁니다. 이 도구는 정답을 만들거나 바꾸지 않습니다.
평가 기준일은 정할 수 없습니다. 실행 대상이 질문에 적힌 날짜나 실행 당일로 평가하며, 그 값을 결과에 기록합니다.
결과에는 원천 자료의 본문이 들어가므로 logs/ 아래 실행마다 새 폴더에 저장합니다 (Git 제외).

대상 프로젝트는 서로 독립이라 이 도구가 진입 함수를 이름으로 불러옵니다. 프로젝트는 이 도구를 참조하지 않습니다.
"""

import argparse                                                                                                           # 평가 범위·프로젝트·실행 옵션을 명령행에서 읽음
import ast                                                                                                                # 문자열로 저장된 문항 목록을 안전하게 Python 리터럴로 해석
import asyncio                                                                                                            # 평가 Controller와 비동기 RAGAS 채점 실행
import hashlib                                                                                                            # 문항 세트와 평가 소스의 SHA-256 지문 계산
import importlib                                                                                                          # 선택한 독립 프로젝트 설정과 진입 함수를 실행 시점에 로딩
import json                                                                                                               # 문항·메타데이터·평가 결과를 JSON으로 읽고 저장
import re                                                                                                                 # 결정 연번과 답변 속 HS 코드 표기 정규화
import subprocess                                                                                                         # 실행 당시 Git 커밋과 작업 트리 상태 기록
from datetime import datetime                                                                                             # 실행별 결과 폴더 이름과 평가 기준 시각 구성
from pathlib import Path                                                                                                  # 질문·소스·로그 경로를 운영체제 독립적으로 결합
from time import perf_counter                                                                                             # 문항별 프로그램 경과 시간 측정

import openai                                                                                                             # SDK의 실제 HTTP 클라이언트 응답을 찾아 사용량을 계측

from common.query_log_config import load_project_environment                                                              # --run 실행 시 환경변수를 로드하고 계획 출력에서는 호출하지 않음

from ..evaluation import EvaluationConfig, EvaluationController, RagasEvaluator                                           # 검색 지표 집계와 선택적 RAGAS 채점에 쓰는 평가 구성요소

BASE = __package__.rsplit(".", 1)[0]                                                                                      # 상위 업무 패키지를 기준으로 네 독립 프로젝트 모듈 경로 구성
ROOT = Path(__file__).resolve().parents[3]                                                                                # 저장소 루트에서 Git 명령과 로그 저장 경로 계산
PACKAGE_ROOT = Path(__file__).resolve().parents[1]                                                                        # 무역 업무 패키지의 문항·프로젝트 소스 위치
QUESTIONS = PACKAGE_ROOT / "docs" / "QUESTION_SET.json"                                                                   # 고정된 평가 질문·정답·지원 범위 파일
OUTPUT = ROOT / "logs" / BASE / "evaluation"                                                                              # 실행별 평가 산출물을 저장하는 Git 제외 경로
# 프로젝트 -> (모듈, 진입 함수)
ENTRY_POINTS = {                                                                                                          # 독립 프로젝트별 모듈 경로와 CLI 진입 함수 이름
    "simple": ("simple.controller.trade_controller", "answer_trade_question"),
    "simple_graph": ("simple_graph.controller.trade_graph_controller", "answer_trade_graph_question"),
    "simple_project": ("simple_project.controller.trade_controller", "answer_trade_question"),
    "simple_project_graph": ("simple_project_graph.controller.trade_graph_controller", "answer_trade_graph_question"),
}
SUPPORTED = "SUPPORTED"                                                                                                   # 데이터셋에서 지원 범위 질문을 표시하는 고정 코드
CASE_GROUP = "결정 사례"                                                                                                      # 검색 지표에서 판정 사례 청크만 추출할 그룹 이름
RAGAS_METRICS = ("faithfulness", "answer_relevancy")                                                                      # 기준 정답(원천 인용)이 필요 없는 지표
PROMPT_FILES = ("question_analysis_service.py", "trade_search_service.py", "trade_answer_service.py")                     # 설정 해시와 별도로 평가에 영향을 주는 질문·검색·답변 소스 지문 대상
# 문항 하나의 최대 호출 수. 질문 분석·HS 후보 선택·답변 생성 / 질문 임베딩
APP_LLM_CALLS, APP_EMBEDDING_CALLS = 3, 1                                                                                 # 질문 분석·후보 선택·답변 생성과 질문 임베딩의 사전 최대치
# 답변 하나의 RAGAS 호출 수 추정. Faithfulness 2 + Answer Relevancy 3 / 임베딩
RAGAS_LLM_CALLS, RAGAS_EMBEDDING_CALLS = 5, 2                                                                             # 현재 평가 설정에서 답변 하나당 추정하는 LLM·임베딩 호출 수
# 100만 토큰당 USD (입력, 출력). 2026-12-09 에 기록한 정가이며 청구액이 아니다.
LLM_PRICE, EMBEDDING_PRICE = (0.10, 0.50), (0.02, 0.0)                                                                    # 입력·출력 토큰 100만 개당 추정 USD 단가 쌍
API_PATHS = ("/chat/completions", "/responses", "/embeddings")                                                            # HTTP 응답 사용량을 읽도록 식별하는 SDK 경로 목록


# ==============================================================
# API 사용량 계측. 프로젝트 소스를 바꾸지 않고 HTTP 응답의 usage 를 읽는다.
# ==============================================================
class UsageMeter:
    """평가 구간에 발생한 OpenAI HTTP 응답의 토큰·호출 수와 추정 비용을 모은다."""

    calls: list[dict]                                                                                                     # 요청별 종류·모델·응답 상태·토큰·단가 추정 레코드
    classes: tuple[type, type]                                                                                            # 계측 래퍼를 일시 적용할 동기·비동기 HTTP 클래스
    originals: tuple[object, object]                                                                                      # Context Manager 종료 때 복원할 원래 send 메서드

    def __init__(self) -> None:
                                                                                                                          # ==============================================================
                                                                                                                          # 계측 자료구조를 비우고 실제 HTTP 클래스는 진입 시 확인
                                                                                                                          # ==============================================================
        """요청별 계측 레코드를 비우고, 실제 클래스 참조는 Context Manager 진입 때 채운다."""
        self.calls: list[dict] = []                                                                                       # 요청 레코드는 평가 실행 동안 누적

    def record(self, request, response) -> None:
                                                                                                                          # ==============================================================
                                                                                                                          # 한 HTTP 응답의 요청 종류·토큰·추정 비용을 기록
                                                                                                                          # ==============================================================
        """알려진 API 경로의 비스트리밍 응답에서 usage를 읽어 호출 레코드를 추가한다."""
        path = next((path for path in API_PATHS if request.url.path.endswith(path)), None)                                # 제너레이터에서 첫 알려진 API 경로를 찾고 없으면 None

        if path is None:                                                                                                  # SDK 호출 경로가 계측 대상으로 지정한 세 API와 다르면 건너뜀
            return                                                                                                        # 인식하지 못한 응답 형식은 비용 집계에 포함하지 않음
        body = response.json() if response.status_code == 200 else {}                                                     # 성공 응답만 JSON을 읽고 실패 응답은 빈 본문으로 계측
        usage = body.get("usage") or {}                                                                                   # usage 누락·None을 빈 토큰 집계로 처리
        embedding = path == "/embeddings"                                                                                 # 임베딩 경로와 LLM 경로를 구분
        tokens_in = usage.get("prompt_tokens", usage.get("input_tokens", 0))                                              # SDK 버전에 따라 입력 토큰 키가 달라질 수 있어 대체 키 사용
        tokens_out = usage.get("completion_tokens", usage.get("output_tokens", 0))                                        # 응답 토큰 키 이름 차이를 수용하고 없으면 0
        price_in, price_out = EMBEDDING_PRICE if embedding else LLM_PRICE                                                 # 호출 종류별 단가 쌍 선택
        self.calls.append({"kind": "embedding" if embedding else "llm", "model": body.get("model"),                       # 응답에서 식별한 API 종류·모델·상태·토큰·비용을 한 레코드로 누적
                           "status": response.status_code, "input_tokens": tokens_in, "output_tokens": tokens_out,
                           "cost": (tokens_in * price_in + tokens_out * price_out) / 1_000_000})

    def since(self, start: int = 0) -> dict:
                                                                                                                          # ==============================================================
                                                                                                                          # 지정 인덱스 뒤의 호출만 집계
                                                                                                                          # ==============================================================
        """start 인덱스 이후 호출만 집계해 문항 또는 전체 평가의 사용량을 반환한다."""
        calls = self.calls[start:]                                                                                        # 시작 인덱스 이후 요청만 골라 문항 단위 집계
        return {"llm_calls": sum(call["kind"] == "llm" for call in calls),                                                # 호출 종류별 수를 Boolean 합산으로 계산
                "embedding_calls": sum(call["kind"] == "embedding" for call in calls),                                    # 임베딩 endpoint 호출 건수
                "failed_calls": sum(call["status"] != 200 for call in calls),                                             # HTTP 상태가 200이 아닌 요청 수
                "input_tokens": sum(call["input_tokens"] for call in calls),                                              # 요청 입력 토큰 합계
                "output_tokens": sum(call["output_tokens"] for call in calls),                                            # 응답 출력 토큰 합계
                "cost_usd": round(sum(call["cost"] for call in calls), 6),                                                # 관측된 토큰 단가 추정 비용을 소수 6자리로 반올림
                "models": sorted({call["model"] for call in calls if call["model"]})}                                     # 실제 응답에서 모델 이름을 모아 정렬

    def __enter__(self) -> "UsageMeter":
                                                                                                                          # ==============================================================
                                                                                                                          # Context Manager 진입: 동기·비동기 전송을 임시 래핑
                                                                                                                          # ==============================================================
        """동기·비동기 HTTP send를 임시 래핑해 비스트리밍 응답을 기록하고 자기 자신을 반환한다.

        Context Manager를 빠져나갈 때 __exit__가 원래 메서드로 복원한다. 이 계측은 SDK HTTP
        경로 중 인식한 일부 응답만 집계하므로 모든 토큰 사용량을 보장하는 계량기가 아니다.
        """
        meter = self                                                                                                      # 중첩 전송 함수가 계측기 인스턴스를 클로저로 기억
                                                                                                                          # openai 가 실제로 쓰는 HTTP 클라이언트 클래스 (openai 3.x 는 httpx2)
        self.classes = (next(k for k in openai.DefaultHttpxClient.__mro__ if k.__name__ == "Client"),                     # SDK 내부 상속 구조에서 동기·비동기 httpx 클라이언트 클래스 탐색
                        next(k for k in openai.DefaultAsyncHttpxClient.__mro__ if k.__name__ == "AsyncClient"))
        send, send_async = self.originals = tuple(kind.send for kind in self.classes)                                     # 원래 동기·비동기 메서드를 저장하고 튜플 언패킹

                                                                                                                          # 아래 두 중첩 함수는 바깥 범위의 send 메서드와 meter를 클로저로 기억한다.
                                                                                                                          # 원래 전송을 먼저 수행한 뒤 스트리밍이 아닌 응답만 기록하므로 응답 자체는 바꾸지 않는다.
        def measured(client, request, **options):                                                                         # 원래 send와 계측기를 캡처한 동기 Context Manager 래퍼
            response = send(client, request, **options)                                                                   # 저장한 원본 HTTP 전송을 그대로 먼저 실행

            if not options.get("stream"):                                                                                 # 스트리밍 본문은 소비하지 않도록 집계 대상에서 제외
                meter.record(request, response)                                                                           # 비스트리밍 응답의 usage만 기록
            return response                                                                                               # 계측은 응답을 바꾸지 않고 원래 객체를 돌려줌

        async def measured_async(client, request, **options):                                                             # 같은 동작을 await 가능한 비동기 전송에 적용하는 중첩 함수
            response = await send_async(client, request, **options)                                                       # 비동기 원본 전송 완료를 기다린 뒤 응답 확보

            if not options.get("stream"):                                                                                 # 비동기 요청도 스트리밍이면 응답 본문 계측을 건너뜀
                meter.record(request, response)                                                                           # 완료된 비스트리밍 응답의 usage만 누적
            return response                                                                                               # 호출자에게 SDK의 원래 응답 객체 전달

        self.classes[0].send, self.classes[1].send = measured, measured_async                                             # Context Manager 범위에서만 SDK 클래스 메서드 임시 교체
        return self                                                                                                       # with 블록의 as 변수에 UsageMeter 제공

    def __exit__(self, *exception) -> None:
                                                                                                                          # ==============================================================
                                                                                                                          # Context Manager 종료: 전역 SDK 클래스 메서드를 원상 복구
                                                                                                                          # ==============================================================
        """예외 여부와 관계없이 SDK 클래스의 원래 동기·비동기 send 메서드를 복구한다."""
        self.classes[0].send, self.classes[1].send = self.originals                                                       # 예외 발생 여부와 무관하게 변경한 SDK 메서드 복원


class BudgetGuard:
    """다음 항목이 지금까지 가장 비쌌던 항목만큼 든다고 보고 예산을 넘으면 시작하지 않는다."""

    meter: UsageMeter                                                                                                     # 실제 응답에서 수집한 호출 비용 기록기
    budget: float                                                                                                         # 사용자가 지정한 누적 추정 비용 상한
    largest: float                                                                                                        # 직전 작업에서 관측한 최대 단건 추정 비용

                                                                                                                          # ==============================================================
                                                                                                                          # 계측기·예산 상한·최대 관측 비용을 초기화
                                                                                                                          # ==============================================================
    def __init__(self, meter: UsageMeter, budget: float) -> None:
        self.meter, self.budget, self.largest = meter, budget, 0.0                                                        # 계측기·누적 상한·아직 관측하지 않은 단건 비용을 설정

                                                                                                                          # ==============================================================
                                                                                                                          # 다음 작업을 시작해도 추정 예산을 넘지 않는지 검사
                                                                                                                          # ==============================================================
    def check(self) -> None:
        spent = self.meter.since()["cost_usd"]                                                                            # 지금까지 계측된 누적 추정 비용 조회

        if spent + self.largest > self.budget:                                                                            # 다음 작업을 직전 최대 단건 비용으로 보수적으로 추정
            raise SystemExit(f"예산 ${self.budget} 를 넘을 수 있어 중단했습니다 (지금까지 추정 ${spent:.4f}).")                               # API 작업 전에 CLI를 중단해 추가 호출을 막음

                                                                                                                          # ==============================================================
                                                                                                                          # 다음 사전 검사에 사용할 단건 최대 비용 갱신
                                                                                                                          # ==============================================================
    def add(self, cost: float) -> None:
        self.largest = max(self.largest, cost)                                                                            # 이후 작업 추정에 사용할 최대 관측 단건 비용 갱신


# ==============================================================
# 예외를 로그에 보존할 제한된 구조로 변환
# ==============================================================
def describe_error(error: Exception) -> dict:
    """예외 유형·HTTP 상태·길이를 제한한 메시지를 평가 오류 레코드 형식으로 바꾼다."""
    return {"error": type(error).__name__, "status_code": getattr(error, "status_code", None),
            "message": str(error)[:300]}                                                                                  # 오류 레코드가 지나치게 커지지 않도록 본문을 최대 300자로 자름


# ==============================================================
# 문항: 파일의 문자열 값(목록 표기)을 목록으로 바꾼다. 내용은 바꾸지 않는다.
# ==============================================================
def parse_list(value: object) -> list:
    return ast.literal_eval(value) if isinstance(value, str) else list(value or [])                                       # 문자열 표기만 안전하게 해석하고 이미 목록이면 복사해 반환


# ==============================================================
# JSON 문항을 지원 범위·ID 조건에 따라 선택
# ==============================================================
def load_questions(scope: str = "all", ids: list[str] | None = None) -> tuple[str, list[dict]]:
    """반환: (문항 세트 판본, 문항 목록). scope: all, supported, unsupported."""
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))                                                              # UTF-8 파일에서 문항 판본과 질문 배열을 로딩
    questions = []                                                                                                        # 필터 조건을 통과한 문항을 원래 순서로 모을 결과

    for item in data["questions"]:                                                                                        # 원본 순서를 유지하며 모든 평가 문항을 검사
        supported = item["support_scope"] == SUPPORTED                                                                    # 현재 문항이 평가 대상 범위 안인지 Boolean으로 구분

        if (ids and item["id"] not in ids) or (scope != "all" and supported != (scope == "supported")):
            continue                                                                                                      # ID 또는 지원 범위 조건에 맞지 않는 문항은 건너뜀
        lists = {key: parse_list(item[key]) for key in ("decision_entries", "expected_codes", "countries", "rules")}      # 문항 JSON에서 문자열로 저장한 네 목록 필드를 Python 목록으로 복원
        questions.append(item | lists)                                                                                    # 원래 문항 값은 보존하고 목록 필드만 정규화해 합침
    return data["version"], questions                                                                                     # 비교 재현에 필요한 판본과 선택 문항을 함께 반환


# ==============================================================
# 실행 결과 → 평가 레코드
# ==============================================================
def case_ranking(result: dict) -> list[str]:
    """검색한 결정 사례 청크의 순위를 결정 ID(CASE:연번) 순위로 바꾼다."""
    hits = sorted((hit for hit in result.get("chunk_hits", []) if hit["group"] == CASE_GROUP),
                  key=lambda hit: hit["final_rank"])                                                                      # lambda 정렬 키로 결합된 최종 순위를 오름차순 적용
    found = (re.match(r"연번\s*(\d+)", hit["unit_locator"] or "") for hit in hits)                                          # 청크 위치에서 결정 연번을 차례로 추출하는 지연 제너레이터
    return list(dict.fromkeys(f"CASE:{match[1]}" for match in found if match))                                            # CASE ID로 변환하고 첫 순위를 보존하면서 중복 제거


# ==============================================================
# 구·신 결과 형식에서 평가용 순위와 실제 근거 순서를 구성
# ==============================================================
def rankings_of(result: dict) -> dict[str, list[str]]:
                                                                                                                          # 옛 구조의 결과는 rankings 를 직접 준다
    if "rankings" in result:                                                                                              # 구형 검색 결과에 순위 맵이 이미 포함된 경우
        rankings = {name: ids for name, ids in result["rankings"].items() if name != "Lookup"}                            # 구 결과 구조의 검색 순위만 복사하고 내부 Lookup 순위는 제외
    else:
        rankings = {"Fused": case_ranking(result)}                                                                        # 새 결과 구조는 사례 청크 순위를 Fused로 계산
    rankings["Evidence"] = [doc["id"] for doc in result["documents"]]                                                     # 답변에 실제로 전달한 근거 순서
    return rankings                                                                                                       # 검색 방식별 순위와 실제 답변 근거 순서를 함께 반환


# ==============================================================
# 결과를 문항의 기존 기대 필드와 대조
# ==============================================================
def checks_of(question: dict, result: dict) -> dict:
    """문항의 기존 정답 필드와 대조한 값. 해당하지 않는 항목은 None 이다."""
    status, documents = result["status"], result["documents"]                                                             # 종료 상태와 답변에 실제 사용된 근거 문서 목록
    hold = question["hold_expected"]                                                                                      # 데이터셋이 기대하는 보류 여부
    cases = [doc for doc in documents if doc["kind"] == "case"]                                                           # 결정 사례 문서만 HS 근거 대조 대상으로 추림
    codes = {code[:6] for doc in cases for code in doc.get("decision", {}).get("decided_hs6", [])}                        # 사례의 결정 HS 번호에서 6자리 코드 집합 구성
    codes |= {item["hs6"] for item in result.get("hs_candidates", [])}                                                    # 검색으로 별도 선택된 HS 후보도 실제 근거 집합에 합침
    answer_digits = re.sub(r"(?<=\d)[.\-](?=\d)", "", result.get("answer") or "")                                         # 답변의 점·하이픈을 지워 숫자 코드 표기 차이 제거
    titles = {doc["title"] for doc in documents if doc["kind"] == "rule"}                                                 # 실제 검색된 규정 제목만 별도 집합으로 구성
    expected_codes, rules = question["expected_codes"], question["rules"]                                                 # 데이터셋에 기록한 기대 번호와 규정 이름
    foreign = [doc["id"] for doc in documents if doc["kind"] == "tariff" and doc["id"].split(":")[1] != "KOR"]            # 한국 이외의 관세 문서 ID를 정책 범위 밖 근거로 계산
    return {                                                                                                              # 응답 상태에 적용 가능한 기대값 대조 결과 구성
                                                                                                                          # YES 는 보류, NO 는 답변을 기대한다. PARTIAL 은 판정하지 않고 상태만 남긴다.
        "hold_as_expected": {"YES": status == "WITHHELD", "NO": status == "ANSWERED"}.get(hold),                          # 기대 보류 결과와 실제 WITHHELD·ANSWERED 상태의 일치 여부
        "codes_in_evidence": (sum(code in codes for code in expected_codes) / len(expected_codes)
                              if expected_codes else None),                                                               # gold 코드 중 검색 근거에 포함된 비율, 정답 없으면 미적용
        "codes_in_answer": (sum(code in answer_digits for code in expected_codes) / len(expected_codes)
                            if expected_codes and status == "ANSWERED" else None),                                        # 정상 답변에 기대 분류번호가 포함된 비율
        "rules_in_evidence": (sum(f"관세율표 {rule}" in titles for rule in rules) / len(rules) if rules else None),           # 기대 규정 이름 중 검색 제목에서 확인된 비율
                                                                                                                          # 지원 범위 밖 문항: 외국 관세율 근거는 없어야 하고 제한·미확인 안내가 있어야 한다
        "foreign_tariff_documents": len(foreign),                                                                         # 한국 이외 영역의 관세 근거 문서 수
        "limit_reported": (bool(result.get("restrictions") or result.get("gaps"))
                           if question["support_scope"] != SUPPORTED else None),                                          # 지원 범위 밖 문항의 제한·미확인 안내 여부만 판정
    }


# ==============================================================
# 문항의 기대 데이터에 따라 평가 유형 표시
# ==============================================================
def question_types(question: dict) -> list[str]:
    types = []                                                                                                            # 문항에 적용되는 검색 품질 평가 유형을 구성

    if question["decision_entries"] or question["expected_codes"]:                                                        # 사례 연번이나 분류번호 정답이 있으면 분류형 문항
        types.append("classification")                                                                                    # 분류 지표 계산용 유형을 추가

    if question["countries"]:                                                                                             # 관세 영역 정답이 있으면 관세형 문항
        types.append("tariff")                                                                                            # 관세 지표 계산용 유형을 추가
    return types or ["general"]                                                                                           # 분류·관세 정답이 없으면 일반 질문으로 반환


def to_record(question: dict, package: str, result: dict, seconds: float) -> dict:
    """실행 결과를 문항·프로젝트·근거·검색 순위·정책 상태가 담긴 평가 레코드로 만든다.

    WITHHELD 안내는 화면에 실제 표시한 answer_text로 남길 수 있지만 정답 답변 필드로 채점하지
    않는다. 그래프 프로젝트는 기존 결과 구조가 제공하는 graph_paths만 추가 근거로 수집한다.
    """
    retrieved = [{"id": doc["id"], "text": doc["text"]} for doc in result["documents"]]                                   # Controller가 답변에 넘긴 실제 근거 ID와 원문을 평가 입력으로 보존
    paths = "\n".join(path["text"] for path in result.get("graph_paths", []))                                             # 그래프 관계 경로가 있는 프로젝트에서 경로 설명을 묶음

    if paths:                                                                                                             # GraphRAG 결과가 경로를 제공했을 때만 관계 설명을 근거에 추가
        retrieved.append({"id": "GRAPH_PATHS", "text": paths})                                                            # GraphRAG 는 프롬프트에 넣은 관계 근거까지 포함
    record = {"sample_id": f"{question['id']}:{package}", "question_id": question["id"], "pipeline": package,             # 질문 ID와 프로젝트를 결합한 유일한 평가 레코드
              "question": question["question"], "support_scope": question["support_scope"],
              "hold_expected": question["hold_expected"], "answerable": question["hold_expected"] != "YES",
              "question_types": question_types(question), "reference": question["expected_answer"],
              "gold": [f"CASE:{entry}" for entry in question["decision_entries"]],
              "rankings": rankings_of(result), "retrieved": retrieved, "status": result["status"],
              "withheld_reason": result.get("withheld_reason"),
              "evaluated_date": (result.get("reference") or {}).get("evaluated_date"),
              "checks": checks_of(question, result), "seconds": round(seconds, 1)}

    if result["status"] == "ANSWERED":                                                                                    # WITHHELD 문구를 자연어 정답 답변으로 평가하지 않도록 구분
        record["answer"] = result["answer"]                                                                               # 정상 답변에만 RAGAS 입력용 answer 필드 추가
    return record                                                                                                         # 질문·근거·상태·검색 순위·실행 시간을 한 레코드로 반환


# ==============================================================
# None을 제외해 프로젝트·지원범위별 검사 평균과 분모 계산
# ==============================================================
def summarize_checks(records: list[dict]) -> dict[str, dict]:
    """{프로젝트·범위: {항목: (평균, 대상 수)}}. None 인 문항은 분모에서 뺀다."""
    groups: dict[str, list[dict]] = {}                                                                                    # 프로젝트·지원 범위별 검사 결과를 모을 그룹 사전

    for record in records:                                                                                                # 실행 레코드마다 프로젝트·지원 범위 그룹 지정
        scope = "supported" if record["support_scope"] == SUPPORTED else "unsupported"                                    # 데이터셋의 지원 범위를 비교 그룹 이름으로 변환
        groups.setdefault(f"{record['pipeline']}:{scope}", []).append(record["checks"])                                   # setdefault로 그룹 목록을 만들거나 기존 목록에 체크 결과 누적
    summary = {}                                                                                                          # 항목별 평균과 실제 분모를 담을 결과 사전

    for name, rows in groups.items():                                                                                     # 그룹 단위로 None이 아닌 항목의 평균 계산
        values = {key: [row[key] for row in rows if row[key] is not None] for key in rows[0]}                             # 해당하지 않는 None 문항을 제외해 지표별 분모 구성
        summary[name] = {key: (round(sum(found) / len(found), 3), len(found)) for key, found in values.items() if found}  # 유효 점수의 평균과 평가에 포함된 항목 수를 함께 저장
    return summary                                                                                                        # 프로젝트·지원 범위 단위의 요약 반환


# ==============================================================
# 실행 조건 기록. 결과를 비교하려면 같은 조건이었는지 확인할 수 있어야 한다.
# ==============================================================
def run_metadata(version: str, questions: list[dict], packages: list[str]) -> dict:
    """평가 시각, Git 상태, 질문 세트 해시, 모델·검색 설정과 주요 소스 해시를 기록한다."""
    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()   # *언패킹으로 하위 명령 인자를 펼치고 Git 표준 출력을 정리

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()                                                              # 파일 바이트 원문으로 실행 조건 비교용 SHA-256 생성

    projects = {}                                                                                                         # 요청된 각 프로젝트의 실행 모델·검색 설정·소스 해시 저장

    for package in packages:                                                                                              # 요청된 독립 프로젝트의 설정만 평가 메타데이터에 포함
        config = importlib.import_module(f"{BASE}.{package}.config")                                                      # 선택한 패키지 설정만 동적으로 불러 평가 재현 정보 수집
        projects[package] = {
            "answer_model": config.ANSWER_MODEL, "embedding_model": config.EMBEDDING_MODEL,
                                                                                                                          # 검색 설정 = 설정 파일의 정수 상수
            "settings": {name: value for name, value in vars(config).items() if name.isupper() and type(value) is int},   # 모듈 공개 설정 중 정수 상수만 검색 조건으로 기록
            "prompt_sources_sha256": {name: digest(PACKAGE_ROOT / package / "service" / name) for name in PROMPT_FILES},
        }
    return {"started_at": datetime.now().astimezone().isoformat(timespec="seconds"),                                      # 시간대가 포함된 평가 시작 시각
            "git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
            "question_set_version": version, "question_set_sha256": digest(QUESTIONS),
            "question_ids": [question["id"] for question in questions], "projects": projects,
            "judge_model": EvaluationConfig().judge_model,
            "judge_embedding_model": EvaluationConfig().embedding_model}


# ==============================================================
# 실행 전 문항 수 기준의 최대 호출 수 추산
# ==============================================================
def call_plan(questions: list[dict], packages: list[str], ragas: bool) -> dict:
    """실행 전에 알 수 있는 최대 호출 수. 보류가 기대되는 문항은 RAGAS 대상에서 뺀다."""
    runs = len(questions) * len(packages)                                                                                 # 질문과 프로젝트 조합별 실행 수
    answers = sum(question["hold_expected"] != "YES" for question in questions) * len(packages) if ragas else 0           # 보류 기대 문항은 RAGAS에서 빼고 정상 답변 가능 건만 추정
    return {"questions": len(questions), "projects": len(packages), "app_llm_calls_max": runs * APP_LLM_CALLS,
            "app_embedding_calls_max": runs * APP_EMBEDDING_CALLS, "ragas_answers_max": answers,
            "ragas_llm_calls": answers * RAGAS_LLM_CALLS, "ragas_embedding_calls": answers * RAGAS_EMBEDDING_CALLS}


# ==============================================================
# 실행. 문항마다 바로 저장해 중간에 끊겨도 결과가 남는다.
# ==============================================================
# ==============================================================
# 실행 중 레코드를 JSONL 마지막에 즉시 보존
# ==============================================================
def append_line(path: Path, row: dict) -> None:
    with path.open("a", encoding="utf-8") as file:                                                                        # 이전 실행 결과를 덮지 않는 append 모드 파일을 열고 블록 종료 시 닫음
        file.write(json.dumps(row, ensure_ascii=False) + "\n")                                                            # JSONL 한 행으로 직렬화해 실행 중 결과를 즉시 보존


def collect(questions: list[dict], packages: list[str], run_directory: Path, meter: UsageMeter,
            guard: BudgetGuard) -> list[dict]:
    """프로젝트별 진입 함수를 동적 import하고 질문마다 실행·계측·즉시 저장한다."""
    records = []                                                                                                          # 성공한 질문 실행 결과를 순서대로 모을 목록

    for package in packages:                                                                                              # 프로젝트마다 독립 진입 함수 한 번 로딩
        module, function = ENTRY_POINTS[package]                                                                          # 설정된 모듈 경로와 진입 함수명을 튜플 언패킹
        run = getattr(importlib.import_module(f"{BASE}.{module}"), function)                                              # 대상 프로젝트 코드를 실행 시점에 불러 지정 진입 함수 획득

        for question in questions:                                                                                        # 선택 질문을 해당 프로젝트에 순서대로 전달
            guard.check()                                                                                                 # 다음 답변 실행 예상 비용이 예산을 넘으면 새 외부 호출 전 중단
            started, first_call = perf_counter(), len(meter.calls)                                                        # 실행 시간과 이 문항의 사용량 시작 인덱스를 기록

            try:                                                                                                          # 업무 호출 예외를 문항 오류로 남기고 다음 조합은 계속 평가
                result = run(question["question"])                                                                        # 평가 대상 Controller 진입점에 질문 문자열 전달
            except Exception as error:                                                                                    # 실패한 문항은 점수에서 빼고 따로 남긴다
                append_line(run_directory / "errors.jsonl",
                            {"sample_id": f"{question['id']}:{package}", **describe_error(error),
                             "usage": meter.since(first_call)})
                print(f"{question['id']}:{package} 실행 실패 {type(error).__name__}", flush=True)
                continue                                                                                                  # 실패한 프로젝트·문항 조합만 건너뛰고 다음 입력은 계속 처리
            record = to_record(question, package, result, perf_counter() - started)                                       # 실제 응답·근거·시간을 공통 평가 레코드로 변환
            record["usage"] = meter.since(first_call)                                                                     # 문항 시작 인덱스 뒤의 API 사용량을 분리 저장
            record["answer_text"] = result.get("answer")                                                                  # 보류 안내를 포함해 실제로 보여준 글
            guard.add(record["usage"]["cost_usd"])                                                                        # 관측한 단건 비용을 다음 호출 전 상한 추정에 반영
            append_line(run_directory / "records.jsonl", record)                                                          # 결과 덮어쓰기 없이 해당 질문 결과를 즉시 JSONL에 추가
            print(f"{record['sample_id']:<28} {record['status']:<10} 보류 기대 {record['hold_expected']:<8}"
                  f"{record['seconds']}s", flush=True)
            records.append(record)                                                                                        # 성공 결과를 최종 검색 지표 계산용 목록에도 보존
    return records                                                                                                        # 실패 문항은 제외된 성공 실행 레코드 반환


# ==============================================================
# 답변 레코드별 비동기 RAGAS 채점과 사용량 기록
# ==============================================================
async def score_ragas(records: list[dict], run_directory: Path, meter: UsageMeter, guard: BudgetGuard) -> None:
    """답변이 있는 레코드만 지정 지표로 채점하고 점수·오류·사용량을 누적 파일에 기록한다."""
    ragas = RagasEvaluator()                                                                                              # 설정된 외부 LLM 평가기를 실행에 필요한 범위에서 생성
    ragas.metric_needs = {name: RagasEvaluator.DEFAULT_NEEDS[name] for name in RAGAS_METRICS}                             # Faithfulness·Answer Relevancy가 요구하는 입력 데이터만 활성화
    scores: dict[str, list[float]] = {}                                                                                   # 프로젝트·지원범위·지표별 점수를 누적할 사전
    guard.largest = 0.0                                                                                                   # 채점 한 건의 비용은 답변 실행과 다르다

    for record in records:                                                                                                # 정상 답변 레코드별로 비동기 RAGAS 채점 수행
        guard.check()                                                                                                     # 다음 RAGAS 호출의 예산 초과 가능성을 사전에 확인
        first_call = len(meter.calls)                                                                                     # 현재 문항 채점에서 발생할 토큰 사용량의 시작점
        scope = "supported" if record["support_scope"] == SUPPORTED else "unsupported"                                    # 점수를 프로젝트와 지원 범위별로 분류

        def save(item: dict, name: str, score: float) -> None:
            print(f"  {item['sample_id']} {name}={score:.3f}", flush=True)                                                # callback으로 도착한 점수를 즉시 표시
            append_line(run_directory / "ragas.jsonl",                                                                    # 결과를 누적 파일에 한 줄씩 바로 기록
                        {"sample_id": item["sample_id"], "metric": name, "score": score})
            scores.setdefault(f"{item['pipeline']}:{scope}:{name}", []).append(score)                                     # 프로젝트·범위·지표별 점수 목록에 누적

        try:                                                                                                              # 문항 채점 오류를 기록하고 다음 문항 처리는 계속
            await ragas.evaluate([record], on_metric_result=save)                                                         # 비동기 채점 완료마다 callback이 점수 파일에 기록
        except Exception as error:
            append_line(run_directory / "errors.jsonl",
                        {"sample_id": record["sample_id"], "stage": "ragas", **describe_error(error)})
        usage = meter.since(first_call)                                                                                   # 해당 RAGAS 레코드 실행 중 발생한 사용량만 계산
        guard.add(usage["cost_usd"])                                                                                      # 관측 비용을 이후 문항의 보수적 예산 검사에 반영
        append_line(run_directory / "ragas_usage.jsonl", {"sample_id": record["sample_id"], **usage})                     # 각 문항의 채점 API 사용량을 별도 JSONL로 저장
    summary = {name: (round(sum(values) / len(values), 3), len(values)) for name, values in scores.items()}               # 지표별 점수 평균과 포함 문항 수 계산
    (run_directory / "ragas_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")                                                   # 질문별 점수 callback 집계를 평균·대상 수 JSON으로 저장
    print(f"[RAGAS: (평균, 대상 수)] {summary}")                                                                               # 저장된 요약을 CLI에도 표시


def main() -> None:
    """기본은 계획만 출력하며 --run일 때만 프로젝트 답변과 외부 평가 호출을 시작한다.

    실행은 충돌하지 않는 새 시각 폴더를 만들고 메타데이터를 보존한다. --ragas는 정상 답변만
    채점하며, finally에서 중간 실패에도 계측된 사용량을 남긴다. --budget은 최근 최대 단건 비용을
    다음 호출 전에 더해 중단 여부를 판단하는 추정 가드이지 API 공급자 차원의 하드 제한은 아니다.
    """
    parser = argparse.ArgumentParser(description="무역 업무 평가")                                                              # 평가 CLI 도움말과 옵션 검증기를 구성
    parser.add_argument("--packages", nargs="+", default=["simple"], choices=ENTRY_POINTS)                                # 평가 대상 업무 프로젝트를 하나 이상 선택
    parser.add_argument("--questions", nargs="+", help="문항 ID (생략하면 전체)")                                                 # 원하는 문항 ID만 선택하고 생략 시 전체 데이터셋 사용
    parser.add_argument("--scope", default="all", choices=("all", "supported", "unsupported"))                            # 지원 범위 기준 필터를 제한된 값으로 받음
    parser.add_argument("--run", action="store_true", help="답변 실행 (유료). 없으면 계획만 출력")                                      # 명시적으로 지정해야 실제 프로젝트 답변 호출
    parser.add_argument("--ragas", action="store_true", help="RAGAS 채점 (유료)")                                             # 별도 지정 시 정상 답변에 추가 채점 실행
    parser.add_argument("--budget", type=float, default=0.7, help="누적 추정 비용 상한 (USD)")                                    # 소프트웨어 계측 기반 예상 비용 상한
    args = parser.parse_args()                                                                                            # 명령행 값을 파싱하고 선택지·자료형 검증
    version, questions = load_questions(args.scope, args.questions)                                                       # 기존 JSON 평가 문항 중 CLI 조건에 해당하는 행 선택

    if not questions:                                                                                                     # 입력 조건이 유효한 문항을 하나도 고르지 못했는지 확인
        parser.error("조건에 맞는 문항이 없습니다.")                                                                                  # 외부 호출 전에 잘못된 실행을 CLI 오류로 종료
    print(json.dumps(call_plan(questions, args.packages, args.ragas), ensure_ascii=False))                                # 실행 전 예상 질문·호출 수를 보여줌

    if not args.run:                                                                                                      # --run 전에는 프로젝트 import·DB/API 작업을 시작하지 않음
        print("계획만 출력했습니다. 실행하려면 --run 을 붙이세요.")                                                                          # 계획 출력 모드와 실제 실행을 명시적으로 구분
        return                                                                                                            # 유료 평가 호출 없이 CLI 종료
    load_project_environment()                                                                                            # 실제 실행 모드에서만 업무 모델·DB 설정 로딩
    run_directory = OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}"                                                            # 매 실행마다 시각이 다른 새 산출 폴더 이름 생성
    run_directory.mkdir(parents=True, exist_ok=False)                                                                     # 같은 초의 기존 결과가 있으면 덮어쓰지 않고 실패
    metadata = run_metadata(version, questions, args.packages)                                                            # Git·질문·모델·검색 설정 지문을 실행 메타데이터로 기록
    (run_directory / "run_meta.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")    # 실행 조건·소스 지문을 별도 파일로 보존
    with UsageMeter() as meter:                                                                                           # 평가 실행 동안 동기·비동기 OpenAI HTTP 응답 사용량을 임시 계측
        guard = BudgetGuard(meter, args.budget)                                                                           # 누적 비용과 최대 단건 비용을 확인할 사전 중단 가드

        try:
            records = collect(questions, args.packages, run_directory, meter, guard)                                      # 선택 프로젝트를 실행하고 문항별 결과를 즉시 보존

            if not records:                                                                                               # 실패·중단으로 평가 가능한 답변이 없는 상태 확인
                raise SystemExit(f"실행에 성공한 문항이 없습니다: {run_directory}")                                                    # 빈 평가 결과를 성공으로 오인하지 않게 종료
            write_metrics(records, run_directory)                                                                         # 기존 EvaluationController에서 검색 지표 집계

            if args.ragas:                                                                                                # RAGAS 요청을 명시한 실행에만 평가 API 추가 호출
                answered = [record for record in records if "answer" in record]                                           # answer 필드가 있는 정상 답변만 채점 입력으로 선택
                asyncio.run(score_ragas(answered, run_directory, meter, guard))                                           # 비동기 RAGAS 채점을 동기 CLI 이벤트 루프에서 완료
        finally:                                                                                                          # 중간에 멈춰도 쓴 만큼은 남긴다
            total = meter.since()                                                                                         # 성공·실패와 관계없이 최종 계측 사용량 스냅샷 확보
            (run_directory / "usage.json").write_text(json.dumps(total, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")                                                   # 예외 유무와 관계없이 전체 사용량 최종 스냅샷 저장
            print(f"[사용량] {total}")                                                                                       # 최종 토큰·호출·추정 비용을 터미널에 표시
    print(f"저장: {run_directory}")                                                                                         # 이번 실행 결과 디렉터리를 안내


# ==============================================================
# 기존 EvaluationController로 검색 지표 및 체크 요약 저장
# ==============================================================
def write_metrics(records: list[dict], run_directory: Path) -> None:
    """검색 레코드를 EvaluationController에 전달하고 검색 지표와 문항별 대조를 저장한다."""
    controller = EvaluationController(EvaluationConfig(max_evaluation_records=len(records)))                              # 현재 실행 레코드 수에 맞춰 기존 검색 평가 Controller 구성
    summary = asyncio.run(controller.run_evaluation(records, run_directory / "metrics"))                                  # 검색 품질 지표를 별도 metrics 하위 폴더에 저장
    checks = summarize_checks(records)                                                                                    # 업무 기대값과 대조한 보조 체크 항목을 평균·분모로 요약
    (run_directory / "checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")        # 기대값 대조 결과와 실제 분모를 JSON으로 저장
    print("\n[검색 지표: 결정 사례 기준]")

    for method, metrics in summary["retrieval_summary"].items():                                                          # 검색 방식별 집계 결과를 읽어 CLI 보고 형식으로 변환
        print(f"  {method}: " + ", ".join(f"{name}={value:.2f}" if isinstance(value, float) else f"{name}={value}"
                                          for name, value in metrics.items()))
    print("[문항 대조: (평균, 대상 수)]")

    for name, values in checks.items():                                                                                   # 지원 범위·프로젝트별 보조 점검 결과 순회
        print(f"  {name}: {values}")                                                                                      # 각 체크의 평균 점수와 대상 수 표시


if __name__ == "__main__":                                                                                                # 직접 모듈 실행인 경우에만 평가 CLI 진입
    main()                                                                                                                # python -m 실행 시에만 CLI 파싱과 평가 흐름 시작
