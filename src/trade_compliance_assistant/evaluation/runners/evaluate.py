"""무역 업무 프로젝트의 실행 결과를 같은 문항·같은 기준으로 평가합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.evaluation.runners.evaluate                   # 계획만 출력 (API 없음)
  ... --run                                  # 답변 실행 (유료)
  ... --run --ragas                          # 정상 답변에 RAGAS Faithfulness·Answer Relevancy 추가 (유료)
  ... --scope supported --questions A01 D01  # 일부 문항만
  ... --run --ragas --budget 0.7             # 누적 추정 비용이 예산을 넘을 것 같으면 중단
  ... --question-file QUESTION_SET_E1.json   # 문항 파일 선택 (docs/ 안의 파일 이름 또는 경로, 기본 QUESTION_SET.json)
  ... --packages simple_project --questions E1-K-T01 --repeat 4   # 같은 문항을 반복 실행 (성능 측정)
  ... --warm-up                              # 측정 전에 프로젝트 자원을 미리 준비해 모든 요청을 warm 으로 기록

Cold·Warm 구분 (레코드의 run_condition): 프로젝트마다 이 프로세스의 첫 요청이 cold(자원 준비 시간 포함, --warm-up 이 없을 때만),
그 뒤의 요청과 --warm-up 으로 미리 준비한 뒤의 요청은 warm 이다. 문항마다 cold 를 따로 재려면 문항마다 새 프로세스로 실행한다.

문항과 정답은 문항 파일(기본 docs/QUESTION_SET.json)의 값을 그대로 씁니다. 이 도구는 정답을 만들거나 바꾸지 않습니다.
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
import os                                                                                                                 # 규정 단계 켜기·끄기 환경변수를 실행 조건에 기록
import re                                                                                                                 # 결정 연번과 답변 속 HS 코드 표기 정규화
import subprocess                                                                                                         # 실행 당시 Git 커밋과 작업 트리 상태 기록
from decimal import Decimal                                                                                               # 세율 숫자를 8.0 과 8 처럼 표기가 달라도 같은 값으로 비교
from datetime import datetime                                                                                             # 실행별 결과 폴더 이름과 평가 기준 시각 구성
from pathlib import Path                                                                                                  # 질문·소스·로그 경로를 운영체제 독립적으로 결합
from time import perf_counter                                                                                             # 문항별 프로그램 경과 시간 측정
from urllib.parse import urlsplit                                                                                         # 로컬 채점 서버 주소 비교 (임시 고정, 설정 파일화 예정(2026-12-23 사용자 결정))

import openai                                                                                                             # SDK의 실제 HTTP 클라이언트 응답을 찾아 사용량을 계측

from common.query_log_config import load_project_environment                                           # --run 실행 시 환경변수를 로드하고 계획 출력에서는 호출하지 않음

from .. import judge_llm                                                                                                  # 잘린 채점 응답 수
from ..judge_llm import judge_backend, judge_info                                                                        # 채점 LLM 선택과 실제 채점 모델 이름
from ..scoring.golden_metrics import METRIC_BASIS, golden_checks                                                                   # 공통 골든셋 규칙 기반 지표(기존 지표와 별개로 추가)
from .. import EvaluationConfig, EvaluationController, RagasEvaluator                                           # 검색 지표 집계와 선택적 RAGAS 채점에 쓰는 평가 구성요소

BASE = __package__.rsplit(".", 2)[0]                                                                                      # 상위 업무 패키지를 기준으로 네 독립 프로젝트 모듈 경로 구성
ROOT = Path(__file__).resolve().parents[4]                                                                                # 저장소 루트에서 Git 명령과 로그 저장 경로 계산
PACKAGE_ROOT = Path(__file__).resolve().parents[2]                                                                        # 무역 업무 패키지의 문항·프로젝트 소스 위치
QUESTIONS = PACKAGE_ROOT / "docs" / "QUESTION_SET.json"                                                                   # 고정된 평가 질문·정답·지원 범위 파일
DOCS = PACKAGE_ROOT / "docs"                                                                                              # 문항 파일을 이름만 주었을 때 찾는 공개 문서 폴더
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

        # 임시 고정, 설정 파일화 예정(2026-12-23 사용자 결정): 로컬 LLM 서버 호출은 비용 0 (호출·토큰 수는 그대로 기록)
        if request.url.host == urlsplit(os.getenv("HYEMI_BASE_URL", "")).hostname:                                        # 채점 요청이 로컬 서버로 갔는지
            price_in, price_out = 0.0, 0.0                                                                                # OpenAI 예산 검사에 넣지 않음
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
# --question-file 값을 실제 문항 파일 경로로 바꿈. 생략하면 기존 QUESTION_SET.json
# 존재하는 경로이거나 docs/ 안의 파일 이름이어야 하며, 찾지 못하면 오류로 알린다.
# ==============================================================
def resolve_question_file(value: str | None) -> Path:
    if value is None:                                                                                                     # 옵션을 생략하면 기존 기본 실행과 같은 파일
        return QUESTIONS                                                                                                  # 기존 실행 방식과의 호환
    for candidate in (Path(value), DOCS / value):                                                                         # 경로로 먼저, 이름으로 docs/ 안에서 찾음

        if candidate.is_file():                                                                                           # 실제 파일인 첫 후보를 사용
            return candidate.resolve()                                                                                    # 상대 경로도 절대 경로로 정리해 해시·기록에 쓴다
    raise FileNotFoundError(f"문항 파일을 찾을 수 없습니다: {value}")                                                                 # 잘못된 파일로 조용히 기본 문항을 평가하지 않는다


# ==============================================================
# JSON 문항을 지원 범위·ID 조건에 따라 선택
# ==============================================================
def load_questions(scope: str = "all", ids: list[str] | None = None, path: Path = QUESTIONS) -> tuple[str, list[dict]]:
    """반환: (문항 세트 판본, 문항 목록). scope: all, supported, unsupported. path: 문항 파일(기본 QUESTION_SET.json)."""
    data = json.loads(path.read_text(encoding="utf-8"))                                                              # UTF-8 파일에서 문항 판본과 질문 배열을 로딩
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
# ==============================================================
# 화면 관세율 표에 나오는 값만 모아 둔다. 답변 문장이 아니라 Oracle 조회 결과를 그대로 옮긴 표 기준이다.
# 사용자가 보는 최종 답변은 답변 문장과 이 표를 합친 것이다(문장은 숫자·세번을 쓰지 않는 것이 제품 설계).
# 표시한 세번 수와 세율 행 수는 다르다. national_count 는 조회된 세번 수, shown_count 는 표에 담은 세번 수이다.
# ==============================================================
def tariff_view(documents: list[dict]) -> dict:
    """{docs: [문서별 세번 수], rows: [표의 세율 한 행씩]}. 관세 문서가 없으면 둘 다 빈 목록."""
    docs, rows = [], []                                                                                                   # 문서 요약과 표 행을 각각 모을 목록

    for doc in documents:                                                                                                 # 정형 관세율 문서만 화면 표 대상
        if doc["kind"] != "tariff":                                                                                       # 사례·규정 문서는 표에 나오지 않음
            continue                                                                                                      # 다음 문서로 이동
        docs.append({"id": doc["id"], "national_count": doc.get("national_count"), "shown_count": doc.get("shown_count")})   # 조회·표시한 세번 수를 분리 기록

        for rate in doc.get("rates", []):                                                                                 # 표에 실제로 표시되는 세율 행
            rows.append({"id": doc["id"], "national_code": rate["national_code"], "rate_kind": rate.get("rate_kind"),     # 영역·HS6 는 문서 ID 에서 읽는다
                         "rate_kind_name": rate.get("rate_kind_name"), "value": rate.get("value")})                       # 구분 이름과 해석된 세율 문장
    return {"docs": docs, "rows": rows}                                                                                   # 결과 레코드에 그대로 저장해 나중에 다시 채점할 수 있다


def rate_percents(value: str | None) -> list[str]:
    """세율 문장에서 % 숫자만 뽑아 정렬한다(8%, 6.5% 형태). 해석된 숫자가 없으면 빈 목록."""
    found = re.findall(r"(\d+(?:\.\d+)?)\s*%", value or "")                                                               # 종가 세율 숫자만 추출
    return sorted({f"{Decimal(number).normalize():f}%" for number in found})                                              # 8.0 과 8 을 같은 값으로 맞춤


def rate_kind_of(row: dict) -> str | None:
    """표 행의 세율 구분을 기본세율 A, WTO협정세율 C 로 정한다. 그 밖의 협정 행은 None."""
    if row.get("rate_kind") == "A" or row.get("rate_kind_name") == "기본세율":                                                # 관세청 부호 A 또는 공식 이름
        return "A"                                                                                                        # 기본세율
    if row.get("rate_kind") == "C" or row.get("rate_kind_name") == "WTO협정세율":                                             # 관세청 부호 C 또는 공식 이름
        return "C"                                                                                                        # WTO협정세율
    return None                                                                                                           # FTA 등 다른 세율은 이번 대조 대상이 아님


# ==============================================================
# 관세율 표를 문항의 기대 세번·세율과 대조한다. 기대값이 없는 문항은 모든 항목이 None(평가 제외).
# 지표는 모두 1.0 이 좋은 값이다. 세번 수(national_count)와 세율 행 수는 서로 다른 값으로 다룬다.
# ==============================================================
def tariff_checks(question: dict, view: dict) -> dict:
    empty = {"codes_in_tariff_table": None, "no_other_codes_in_table": None, "national_codes_reported": None,
             "tariff_rows_match": None, "not_collapsed_to_one_code": None}                                                # 기대 표가 없을 때의 평가 제외 값
    expected = [entry for entry in question.get("expected_tariffs", []) if entry["territory"] == "KOR"]                   # 한국 기대 표만 대조(미지원 국가는 별도 문항)

    if not expected:                                                                                                      # 관세율 표를 기대하지 않는 문항
        return empty                                                                                                      # 모든 표 지표를 평가 제외로 둠
    covered = capacity = reported = other = 0                                                                             # 기대 세번 중 표에 있는 수, 비교할 수, 세번 수 일치 문서 수, 기대 밖 세번 수
    pairs: dict[tuple[str, str, str], tuple[set[str], set[str]]] = {}                                                     # (HS6, 세번, 구분) → (기대 세율 집합, 표 세율 집합)
    shown_codes: set[str] = set()                                                                                         # 표에 실제로 나온 모든 기대 HS6 안의 세번

    for entry in expected:                                                                                                # 기대 HS6 마다 같은 HS6 의 표 문서를 찾아 대조
        doc_id = f"TARIFF:KOR:{entry['hs6']}"                                                                             # 화면 표 문서 ID 규칙
        doc = next((item for item in view["docs"] if item["id"] == doc_id), None)                                         # 이 HS6 의 관세 문서(없으면 표시 안 됨)
        rows = [row for row in view["rows"] if row["id"] == doc_id]                                                       # 이 문서의 표 행
        codes = {row["national_code"] for row in rows}                                                                    # 표에 나온 세번(세율 행 수가 아니라 서로 다른 번호)
        wanted = set(entry["national_codes"])                                                                             # 기대 세번 집합
        limited = bool(doc) and (doc.get("national_count") or 0) > (doc.get("shown_count") or 0)                          # 조회한 세번이 표시 상한 때문에 일부만 표에 나왔는가
        covered += len(codes & wanted)                                                                                    # 기대 세번 중 표에 나온 수
        capacity += min(len(wanted), doc["shown_count"]) if limited else len(wanted)                                      # 상한 때문에 못 보이는 세번만 기대에서 뺀다(상한이 아니면 기대 전체)
        reported += int(bool(doc) and doc.get("national_count") == len(wanted))                                           # 조회된 세번 수가 기대 세번 수와 같은가
        other += len(codes - wanted)                                                                                      # 같은 6자리의 다른 세부 번호 혼입
        shown_codes |= codes                                                                                              # 아래 축소 검사용 합집합

        for kind, key in (("A", "basic_A"), ("C", "wto_C")):                                                              # 기본세율·WTO협정세율만 값까지 대조
            for code in codes | set(entry.get(key, {})) if codes else set():                                              # 표에 있는 세번과 기대 세번 중 표에 나온 것만
                if code not in codes:                                                                                     # 표에 나오지 않은 세번의 세율은 대조하지 않음
                    continue                                                                                              # 상한으로 가려진 세번은 건너뜀
                found = {percent for row in rows if row["national_code"] == code and rate_kind_of(row) == kind
                         for percent in rate_percents(row["value"])}                                                      # 표의 이 세번·구분 세율 집합
                pairs[(entry["hs6"], code, kind)] = (set(entry.get(key, {}).get(code, [])), found)                        # 기대와 표를 나란히 보관
    checked = list(pairs.values())                                                                                        # 대조할 (기대, 표) 쌍
    multi = question.get("multi_code_expected") is True                                                                   # 6자리 하나에 세부 번호가 여럿이라 하나로 줄이면 안 되는 문항
    return {"codes_in_tariff_table": covered / capacity if capacity else None,                                            # 기대 세번이 표에 나온 비율
            "no_other_codes_in_table": 1.0 if other == 0 else 0.0,                                                        # 기대 밖 세부 번호 혼입이 없으면 1
            "national_codes_reported": reported / len(expected),                                                          # 조회 세번 수가 기대와 같은 HS6 비율
            "tariff_rows_match": (sum(want == got for want, got in checked) / len(checked) if checked else 0.0),          # 세번·구분별 세율 집합이 기대와 같은 비율
            "not_collapsed_to_one_code": (1.0 if len(shown_codes) >= 2 else 0.0) if multi else None}                      # 여러 세부 번호 문항을 하나로 줄이지 않았는가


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
    view = tariff_view(documents)                                                                                         # 화면 관세율 표에 나오는 세번·세율 (답변 문장이 아님)
    codes |= {row["id"].split(":")[2] for row in view["rows"]}                                                            # 정형 조회한 HS6 도 검색 근거로 인정
    national = {row["national_code"] for row in view["rows"]}                                                             # HSK 10자리 직접 조회의 근거는 표의 국가 세번
    hs6_expected = [code for code in expected_codes if len(code) <= 6]                                                    # 답변 문장 안에서 찾는 번호는 HS 6자리 이하만
    foreign = [doc["id"] for doc in documents if doc["kind"] == "tariff" and doc["id"].split(":")[1] != "KOR"]            # 한국 이외의 관세 문서 ID를 정책 범위 밖 근거로 계산
    wanted_graph = set(question.get("expected_graph_entries_oracle") or [])                                               # 공통 골든셋의 관계 탐색 정답 연번 (없는 문항은 평가 제외)
    found_graph = {path["entry_no"] for trace in ((result.get("graph") or {}).get("traversals") or [])
                   if trace["name"] == question.get("graph_traversal") for path in trace["paths"]}                        # 정답 탐색 종류가 실제로 찾은 결정 연번
    return {                                                                                                              # 응답 상태에 적용 가능한 기대값 대조 결과 구성
                                                                                                                          # YES 는 보류, NO 는 답변을 기대한다. PARTIAL 은 판정하지 않고 상태만 남긴다.
        "hold_as_expected": {"YES": status == "WITHHELD", "NO": status == "ANSWERED"}.get(hold),                          # 기대 보류 결과와 실제 WITHHELD·ANSWERED 상태의 일치 여부
        "codes_in_evidence": (sum((code in national) if len(code) > 6 else (code in codes) for code in expected_codes)
                              / len(expected_codes) if expected_codes else None),                                                               # gold 코드 중 검색 근거에 포함된 비율, 정답 없으면 미적용
        "codes_in_answer": (sum(code in answer_digits for code in hs6_expected) / len(hs6_expected)
                            if hs6_expected and status == "ANSWERED" else None),                                        # 정상 답변에 기대 분류번호가 포함된 비율
        "rules_in_evidence": (sum(f"관세율표 {rule}" in titles for rule in rules) / len(rules) if rules else None),           # 기대 규정 이름 중 검색 제목에서 확인된 비율
                                                                                                                          # 지원 범위 밖 문항: 외국 관세율 근거는 없어야 하고 제한·미확인 안내가 있어야 한다
        "graph_relation_recall": len(wanted_graph & found_graph) / len(wanted_graph) if wanted_graph else None,               # 정답 관계 연번 중 탐색이 찾은 비율
        "graph_relation_precision": (len(wanted_graph & found_graph) / len(found_graph) if found_graph else 0.0) if wanted_graph else None,  # 탐색이 찾은 연번 중 정답인 비율
        **golden_checks(question, result),                                                                                    # 골든셋 규칙 기반 지표(분류 결과 유형·구성품 대응·잘못된 확정·지원 밖 세율)
        **tariff_checks(question, view),                                                                                  # 표 기준 지표(표시 세번·세율·혼입·축소)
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
              "hs_candidates": result.get("hs_candidates", []),                                                         # 저장 기록만으로 규칙 지표·LLM Judge 를 다시 계산할 수 있게 구성품별 HS 후보를 남긴다
              "withheld_reason": result.get("withheld_reason"),
              "evaluated_date": (result.get("reference") or {}).get("evaluated_date"),
              "checks": checks_of(question, result), "tariff_table": tariff_view(result["documents"]),
              **({"comparison_group": "common" if len(question.get("applicable_packages", ENTRY_POINTS)) == len(ENTRY_POINTS) else "package_specific"}
                 if "golden_type" in question else {}),                                                                 # 공통 골든셋 문항만: 공통 비교와 패키지 전용 결과를 따로 집계
              "verification": result.get("verification"), "recovery": result.get("recovery"),
              "seconds": round(seconds, 1)}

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

        if "comparison_group" in record:                                                                                  # 공통 골든셋 문항은 공통 비교와 패키지 전용 결과를 별도 그룹으로도 집계
            groups.setdefault(f"{record['pipeline']}:{record['comparison_group']}", []).append(record["checks"])
    summary = {}                                                                                                          # 항목별 평균과 실제 분모를 담을 결과 사전

    for name, rows in groups.items():                                                                                     # 그룹 단위로 None이 아닌 항목의 평균 계산
        values = {key: [row[key] for row in rows if row[key] is not None] for key in rows[0]}                             # 해당하지 않는 None 문항을 제외해 지표별 분모 구성
        summary[name] = {key: (round(sum(found) / len(found), 3), len(found)) for key, found in values.items() if found}  # 유효 점수의 평균과 평가에 포함된 항목 수를 함께 저장
    return summary                                                                                                        # 프로젝트·지원 범위 단위의 요약 반환


# ==============================================================
# 실행 조건 기록. 결과를 비교하려면 같은 조건이었는지 확인할 수 있어야 한다.
# ==============================================================
def run_metadata(version: str, questions: list[dict], packages: list[str], question_file: Path = QUESTIONS,
                 options: dict | None = None) -> dict:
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
            "question_set_version": version, "question_set_file": question_file.name, "question_set_sha256": digest(question_file),
            "run_options": options or {}, "rule_metric_basis": METRIC_BASIS,
            "rule_navigation": os.getenv("TRADE_RULE_NAVIGATION", "1").strip() != "0",                                    # simple 계열 규정 단계(류 → 주 → 호) 사용 여부
            "question_ids": [question["id"] for question in questions], "projects": projects,
            "judge_llm": judge_backend(),                                                                                 # local 또는 openai
            "judge_model": judge_info(EvaluationConfig().judge_model)[1],                                                 # 채점에 쓰는 모델 이름
            "judge_embedding_model": EvaluationConfig().embedding_model}


# ==============================================================
# 실행 전 문항 수 기준의 최대 호출 수 추산
# ==============================================================
def call_plan(questions: list[dict], packages: list[str], ragas: bool, repeat: int = 1) -> dict:
    """실행 전에 알 수 있는 최대 호출 수. 보류가 기대되는 문항은 RAGAS 대상에서 뺀다.

    문항 파일에 applicable_packages 가 있으면 그 프로젝트에서만 실행하고, repeat 는 같은 조합을 반복하는 횟수다.
    estimated_calls 는 문항 파일의 estimated_calls_per_run(상한 추정)을 합친 값이며 파일에 없으면 들어가지 않는다."""
    pairs = [(question, package) for question in questions for package in packages if applies(question, package)]         # 실제로 실행할 (문항, 프로젝트) 조합
    runs = len(pairs) * repeat                                                                                            # 조합별 반복을 포함한 요청 수
    answers = sum(question["hold_expected"] != "YES" for question, _ in pairs) * repeat if ragas else 0                   # 보류 기대 문항은 RAGAS에서 빼고 정상 답변 가능 건만 추정
    plan = {"questions": len(questions), "projects": len(packages), "runs": runs, "repeat": repeat, "app_llm_calls_max": runs * APP_LLM_CALLS,
            "app_embedding_calls_max": runs * APP_EMBEDDING_CALLS, "ragas_answers_max": answers,
            "ragas_llm_calls": answers * RAGAS_LLM_CALLS, "ragas_embedding_calls": answers * RAGAS_EMBEDDING_CALLS}
    estimates = [question["estimated_calls_per_run"][package] for question, package in pairs if "estimated_calls_per_run" in question]  # 문항 파일이 제공한 요청당 추정 호출 수

    if estimates:                                                                                                         # 추정값이 있는 문항 파일만 합계를 덧붙임
        plan["estimated_calls"] = {"chat": sum(item["chat"] for item in estimates) * repeat,                              # 업무 LLM과 Guardrails LLM 호출의 상한 추정
                                     "embedding": sum(item["embedding"] for item in estimates) * repeat}
    return plan


# ==============================================================
# 문항이 이 프로젝트에서 실행 대상인지 판단. 문항 파일에 applicable_packages 가 없으면 모든 프로젝트
# ==============================================================
def applies(question: dict, package: str) -> bool:
    return package in question.get("applicable_packages", ENTRY_POINTS)                                                   # 그래프·Guardrails 전용 문항을 해당 없는 프로젝트에서 돌리지 않음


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
            guard: BudgetGuard, repeat: int = 1, warm_up: bool = False) -> list[dict]:
    """프로젝트별 진입 함수를 동적 import하고 질문마다 실행·계측·즉시 저장한다.

    repeat 만큼 같은 문항을 연속 실행하며(repeat>1 이면 sample_id 에 #번호), warm_up 이면 측정 전에 프로젝트 자원을 미리 준비한다.
    run_condition: 프로젝트의 이 프로세스 첫 요청은 cold(--warm-up 이 없을 때), 그 밖은 warm."""
    records = []                                                                                                          # 성공한 질문 실행 결과를 순서대로 모을 목록

    for package in packages:                                                                                              # 프로젝트마다 독립 진입 함수 한 번 로딩
        module, function = ENTRY_POINTS[package]                                                                          # 설정된 모듈 경로와 진입 함수명을 튜플 언패킹
        controller = importlib.import_module(f"{BASE}.{module}")                                                          # 대상 프로젝트 Controller 모듈을 실행 시점에 불러옴
        run = getattr(controller, function)                                                                               # 대상 프로젝트 코드를 실행 시점에 불러 지정 진입 함수 획득
        performance_module = importlib.import_module(f"{BASE}.{package}.performance")                                     # 실패한 요청의 ID(performance.log·error.log 와 같은 값)를 읽을 프로젝트 성능 모듈
        warmed = False                                                                                                    # 이 프로세스에서 이 프로젝트가 이미 자원을 준비했는지(첫 요청이 cold 인지) 구분

        if warm_up:                                                                                                       # 측정 전에 연결 풀·Client 를 미리 만들도록 요청한 경우만
            controller.warm_up()                                                                                          # 프로젝트가 제공하는 준비 함수를 호출(측정 요청에는 포함되지 않음)
            warmed = True                                                                                                 # 이후 모든 요청은 warm 으로 기록

        jobs: list[tuple[dict, int]] = []                                                                                 # 이 프로젝트에서 실행할 (문항, 반복 번호) 목록

        for question in questions:                                                                                        # 선택 문항 중 이 프로젝트에 해당하는 것만 골라 반복 횟수만큼 펼침

            if applies(question, package):                                                                                # 그래프·Guardrails 전용 문항은 해당 없는 프로젝트에서 제외

                for index in range(1, repeat + 1):                                                                        # 같은 문항을 연속 반복(성능 측정용, 기본 1회)
                    jobs.append((question, index))                                                                        # 순서를 보존해 실행 목록에 추가

        for question, index in jobs:                                                                                      # 목록 순서대로 실행
            sample_id = f"{question['id']}:{package}" + (f"#{index}" if repeat > 1 else "")                               # 반복 실행끼리 구분되는 ID(반복 1회면 기존 형식)
            condition = "warm" if warmed else "cold"                                                                      # 이 요청 시점의 자원 준비 상태
            warmed = True                                                                                                 # 첫 요청(성공·실패 무관) 뒤에는 자원이 준비된 것으로 본다
            guard.check()                                                                                                 # 다음 답변 실행 예상 비용이 예산을 넘으면 새 외부 호출 전 중단
            started, first_call = perf_counter(), len(meter.calls)                                                        # 실행 시간과 이 문항의 사용량 시작 인덱스를 기록

            try:                                                                                                          # 업무 호출 예외를 문항 오류로 남기고 다음 조합은 계속 평가
                result = run(question["question"])                                                                        # 평가 대상 Controller 진입점에 질문 문자열 전달
            except Exception as error:                                                                                    # 실패한 문항은 점수에서 빼고 따로 남긴다
                append_line(run_directory / "errors.jsonl",
                            {"sample_id": sample_id, **describe_error(error), "run_condition": condition, "repeat_index": index,
                             "request_id": performance_module.last_request_id,
                             "usage": meter.since(first_call)})
                print(f"{sample_id} 실행 실패 {type(error).__name__}", flush=True)
                continue                                                                                                  # 실패한 프로젝트·문항 조합만 건너뛰고 다음 입력은 계속 처리
            record = to_record(question, package, result, perf_counter() - started)                                       # 실제 응답·근거·시간을 공통 평가 레코드로 변환
            record |= {"sample_id": sample_id, "run_condition": condition, "repeat_index": index,
                       "request_id": result.get("request_id")}                                                            # performance.log 와 연결하는 요청 ID(결과에 없으면 None)
            record["usage"] = meter.since(first_call)                                                                     # 문항 시작 인덱스 뒤의 API 사용량을 분리 저장
            record["answer_text"] = result.get("answer")                                                                  # 보류 안내를 포함해 실제로 보여준 글
            guard.add(record["usage"]["cost_usd"])                                                                        # 관측한 단건 비용을 다음 호출 전 상한 추정에 반영
            append_line(run_directory / "records.jsonl", record)                                                          # 결과 덮어쓰기 없이 해당 질문 결과를 즉시 JSONL에 추가
            print(f"{record['sample_id']:<30} {condition:<5} {record['status']:<10} 보류 기대 {record['hold_expected']:<8}"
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

    failed, truncated_records, truncated_before = 0, 0, judge_llm.truncated_responses                                     # 실패·잘림은 점수와 따로 셈

    for record in records:                                                                                                # 정상 답변 레코드별로 비동기 RAGAS 채점 수행
        cut_before = judge_llm.truncated_responses
        guard.check()                                                                                                     # 다음 RAGAS 호출의 예산 초과 가능성을 사전에 확인
        first_call = len(meter.calls)                                                                                     # 현재 문항 채점에서 발생할 토큰 사용량의 시작점
        scope = "supported" if record["support_scope"] == SUPPORTED else "unsupported"                                    # 점수를 프로젝트와 지원 범위별로 분류

        def save(item: dict, name: str, score: float) -> None:
            print(f"  {item['sample_id']} {name}={score:.3f}", flush=True)                                                # callback으로 도착한 점수를 즉시 표시
            append_line(run_directory / "ragas.jsonl",                                                                    # 결과를 누적 파일에 한 줄씩 바로 기록
                        {"sample_id": item["sample_id"], "metric": name, "score": score, "judge_model": ragas.used_judge_model})
            scores.setdefault(f"{item['pipeline']}:{scope}:{name}", []).append(score)                                     # 프로젝트·범위·지표별 점수 목록에 누적

        try:                                                                                                              # 문항 채점 오류를 기록하고 다음 문항 처리는 계속
            await ragas.evaluate([record], on_metric_result=save)                                                         # 비동기 채점 완료마다 callback이 점수 파일에 기록
        except Exception as error:
            failed += 1
            append_line(run_directory / "errors.jsonl",
                        {"sample_id": record["sample_id"], "stage": "ragas", **describe_error(error)})
        truncated_records += judge_llm.truncated_responses > cut_before
        usage = meter.since(first_call)                                                                                   # 해당 RAGAS 레코드 실행 중 발생한 사용량만 계산
        guard.add(usage["cost_usd"])                                                                                      # 관측 비용을 이후 문항의 보수적 예산 검사에 반영
        append_line(run_directory / "ragas_usage.jsonl",                                                                  # 각 문항의 채점 API 사용량을 별도 JSONL로 저장
                    {"sample_id": record["sample_id"], "judge_model": ragas.used_judge_model, **usage})
    summary = {name: (round(sum(values) / len(values), 3), len(values)) for name, values in scores.items()}               # 지표별 점수 평균과 포함 문항 수 계산
    (run_directory / "ragas_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")                                                   # 질문별 점수 callback 집계를 평균·대상 수 JSON으로 저장
    counts = {"judge_model": ragas.used_judge_model, "attempted": len(records), "failed": failed,
              # 잘림은 로컬 채점만 셈. OpenAI 채점은 측정하지 않아 None
              "truncated_records": truncated_records if judge_backend() == "local" else None,
              "truncated_responses": judge_llm.truncated_responses - truncated_before if judge_backend() == "local" else None}
    (run_directory / "ragas_run_counts.json").write_text(json.dumps(counts, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[RAGAS 채점 실패·잘림] {counts}")
    print(f"[RAGAS 채점 모델: {ragas.used_judge_model} (평균, 대상 수)] {summary}")                                                   # 저장된 요약을 CLI에도 표시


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
    parser.add_argument("--question-file", help="문항 파일(docs/ 안의 이름 또는 경로). 생략하면 QUESTION_SET.json")                       # 다른 평가 문항 세트를 선택할 수 있게 하되 기본 실행은 그대로
    parser.add_argument("--repeat", type=int, default=1, help="같은 문항을 프로젝트마다 반복 실행하는 횟수(성능 측정용)")                         # 반복 실행 횟수. 기본 1이면 기존과 같은 한 번 실행
    parser.add_argument("--warm-up", action="store_true", help="측정 전에 프로젝트 자원을 미리 준비(모든 요청을 warm 으로 기록)")                 # 지정하지 않으면 프로젝트의 첫 요청이 cold 로 기록
    args = parser.parse_args()                                                                                            # 명령행 값을 파싱하고 선택지·자료형 검증

    if args.repeat < 1:                                                                                                   # 반복 횟수는 1 이상이어야 의미가 있다
        parser.error("--repeat 는 1 이상이어야 합니다.")                                                                            # 외부 호출 전에 잘못된 값을 CLI 오류로 알림
    question_file = resolve_question_file(args.question_file)                                                             # 선택한 문항 파일 경로(생략하면 기존 파일)
    version, questions = load_questions(args.scope, args.questions, question_file)                                                       # 기존 JSON 평가 문항 중 CLI 조건에 해당하는 행 선택

    if not questions:                                                                                                     # 입력 조건이 유효한 문항을 하나도 고르지 못했는지 확인
        parser.error("조건에 맞는 문항이 없습니다.")                                                                                  # 외부 호출 전에 잘못된 실행을 CLI 오류로 종료
    print(json.dumps(call_plan(questions, args.packages, args.ragas, args.repeat), ensure_ascii=False))                                # 실행 전 예상 질문·호출 수를 보여줌

    if not args.run:                                                                                                      # --run 전에는 프로젝트 import·DB/API 작업을 시작하지 않음
        print("계획만 출력했습니다. 실행하려면 --run 을 붙이세요.")                                                                          # 계획 출력 모드와 실제 실행을 명시적으로 구분
        return                                                                                                            # 유료 평가 호출 없이 CLI 종료
    load_project_environment()                                                                                            # 실제 실행 모드에서만 업무 모델·DB 설정 로딩
    run_directory = OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}"                                                            # 매 실행마다 시각이 다른 새 산출 폴더 이름 생성
    run_directory.mkdir(parents=True, exist_ok=False)                                                                     # 같은 초의 기존 결과가 있으면 덮어쓰지 않고 실패
    metadata = run_metadata(version, questions, args.packages, question_file,
                            {"repeat": args.repeat, "warm_up": args.warm_up})                                                            # Git·질문·모델·검색 설정 지문을 실행 메타데이터로 기록
    (run_directory / "run_meta.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")    # 실행 조건·소스 지문을 별도 파일로 보존
    with UsageMeter() as meter:                                                                                           # 평가 실행 동안 동기·비동기 OpenAI HTTP 응답 사용량을 임시 계측
        guard = BudgetGuard(meter, args.budget)                                                                           # 누적 비용과 최대 단건 비용을 확인할 사전 중단 가드

        try:
            records = collect(questions, args.packages, run_directory, meter, guard, args.repeat, args.warm_up)                                      # 선택 프로젝트를 실행하고 문항별 결과를 즉시 보존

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
