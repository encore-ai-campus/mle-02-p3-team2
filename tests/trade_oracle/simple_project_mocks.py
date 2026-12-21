"""승인된 Project 계열 테스트가 OpenAI·Guardrails 경계를 대체하는 모의 도구다.

LangChain·LangGraph·Agent·Repository 호출 흐름은 실제 구현을 통과하지만, 이 도구가 OpenAI의
HTTP 응답과 Guardrails의 판정만 결정한다. 실제 모델의 판단 품질이나 실제 Guardrails 엔진 동작을
검증하지 않으며, 임베딩은 별도 Fixture가 Oracle에서 읽은 기존 벡터를 돌려준다.
"""

import json                                                                                                                     # OpenAI 요청 본문과 모의 JSON 응답을 처리한다
import re                                                                                                                       # 프롬프트의 근거 ID·세번 형식을 찾는다
import traceback                                                                                                                # 응답 생성 오류의 실제 원인을 테스트 출력에 남긴다
from collections.abc import Callable                                                                                            # 모의 답변 목록에 저장되는 응답 생성 함수의 타입

import httpx2                                                                                                                   # OpenAI SDK와 같은 HTTP 요청·응답 자료형을 사용한다

DOC_ID = re.compile(r"^\[((?:CASE|RULE):\d+|TARIFF:[A-Z]+:\d{6})\]", re.M)                                                      # 근거 프롬프트에서 모의 답변에 재사용할 문서 ID 패턴
CANDIDATE = re.compile(r"^- [^\n]*?: (\d{4}\.\d{2}) ", re.M)                                                                    # HS 후보 목록에서 6자리 코드를 찾는 패턴


# ==============================================================
# 프롬프트 안의 근거 ID와 HS 후보를 인용하는 기본 모의 답변 생성
# ==============================================================
def default_answer(content: str) -> str:
    """최대 3개 근거 ID와 중복 제거한 세번 후보를 사용해 예측 가능한 답변을 만든다."""
    # 입력: 실제 서비스가 만든 프롬프트 본문
    # 반환: 테스트 코드 검사를 통과할 수 있는 고정 형식 문자열
    cited = "".join(f"[{doc_id}]" for doc_id in DOC_ID.findall(content)[:3])                                                    # 정규식으로 찾은 앞의 세 근거를 인용 표기로 연결
    codes = list(dict.fromkeys(CANDIDATE.findall(content)))                                                                     # 발견 순서를 유지하면서 같은 후보를 한 번만 남김
    listed = f" 품목분류 번호 후보는 {', '.join(codes)} 입니다." if codes else ""                                                           # 후보가 있을 때만 답변에 후보 안내를 추가
    return f"근거 자료에 따른 안내입니다. {cited}{listed}"                                                                                  # 업무 답변이 아니라 테스트용 고정 문장 반환


# ==============================================================
# HS 선택 프롬프트에서 구성품과 번호를 읽어 각 품목에 같은 모의 선택을 반환
# ==============================================================
def default_selection(content: str) -> dict:
    # 입력: HsSelection 요청 프롬프트 본문
    # 반환: 구성품별 hs6·사유·결정 연번을 담은 구조화 응답 딕셔너리
    goods = re.search(r"^구성품: (.+)$", content, re.M).group(1).split(", ")                                                       # 프롬프트가 전달한 구성품 목록을 쉼표 기준으로 복원
    code = re.search(r"^(\d{6}):", content, re.M).group(1)                                                                      # 프롬프트의 첫 6자리 HS 후보를 모의 선택값으로 사용
    entries = [int(value) for value in re.findall(r"연번 (\d+):", content)]                                                       # 원문에 나온 연번을 정수로 바꾸며 적합성 판단은 업무 코드에 맡김
    return {"candidates": [{"component": name, "hs6": code, "reason": "모의 선택", "entries": entries} for name in goods]}          # 각 구성품에 동일한 테스트용 선택 구조 반환


# ==============================================================
# 실제 OpenAI 요청 형식을 읽어 고정된 응답으로 바꾸는 테스트 전용 클라이언트
# ==============================================================
class MockLLM:
    # ==============================================================
    # 인스턴스별 응답 설정과 호출 이력을 타입으로 선언
    # ==============================================================
    # 임베딩·구조화 출력·자유 답변·실패 상황을 선택할 수 있다.
    vector: list[float]                                                                                                         # 임베딩 요청에 재사용할 Oracle 저장 벡터
    analysis: dict                                                                                                              # QuestionAnalysis 구조화 응답
    verdicts: list[str]                                                                                                         # Verification 결과 순서; 마지막 값은 이후에도 재사용
    answers: list[str | Callable[[str], str]]                                                                                   # 문자열 또는 프롬프트를 받아 답변을 만드는 콜백
    failing: set[str]                                                                                                           # HTTP 500을 반환하도록 설정한 Tool·Agent 이름
    calls: list[str]                                                                                                            # 임베딩·Tool·답변·Guardrails 호출 순서
    prompts: dict[str, list[str]]                                                                                               # 이름별로 모은 사용자 입력 프롬프트
    systems: dict[str, list[str]]                                                                                               # 이름별로 모은 시스템 지시문
    rails: dict[tuple[str, str], str]                                                                                           # (설정 이름, input/output)별 모의 차단 판정

    # ==============================================================
    # 테스트별 벡터와 기본 응답 상태를 받아 모의 클라이언트 초기화
    # ==============================================================
    def __init__(self, vector: list[float]) -> None:
        self.vector = vector                                                                                                    # Oracle에서 읽은 기존 임베딩을 응답에 보관
        self.analysis: dict = {}                                                                                                # 기본은 빈 분석 결과이며 각 테스트가 필요한 필드를 설정
        self.verdicts: list[str] = ["supported"]                                                                                # 검증 요청별 응답 순서를 지정하고 마지막 결과는 반복 사용
        self.answers: list = [default_answer]                                                                                   # 기본 답변은 근거 프롬프트 기반 함수로 생성
        self.failing: set[str] = set()                                                                                          # 실패를 지정하지 않은 호출은 정상 모의 응답
        self.calls: list[str] = []                                                                                              # 테스트가 실행 순서를 사후 확인하도록 빈 목록으로 시작
        self.prompts: dict[str, list[str]] = {}                                                                                 # 요청 이름이 처음 등장할 때 프롬프트 목록을 만든다
        self.systems: dict[str, list[str]] = {}                                                                                 # 요청 이름별 시스템 지시문 기록을 시작
        self.rails: dict[tuple[str, str], str] = {}                                                                             # 별도 설정이 없으면 Guardrails 모의 판정은 통과 상태
        self.chapters: dict = {"chapters": [{"chapter": "33", "reason": "화장품"}]}                                                # 규정 단계 류 고르기 기본 응답
        self.rule_step: dict = {"notes": [], "headings": [{"heading": "3304", "quote": "미용", "reason": "입술 화장품"}],
                                "questions": []}                                                                                # 규정 단계 주·호 기본 응답

    # ==============================================================
    # 지정한 요청 이름을 실패 응답 대상으로 추가
    # ==============================================================
    def fail(self, name: str) -> None:
        self.failing.add(name)                                                                                                  # 이후 해당 이름으로 온 요청을 HTTP 오류 응답으로 바꿈

    # ==============================================================
    # 응답 목록에서 다음 값을 꺼내되 한 값이면 이후 호출에도 재사용
    # ==============================================================
    def take(self, values: list):
        return values.pop(0) if len(values) > 1 else values[0]                                                                  # 여러 시나리오는 순차 소비하고 단일 기본값은 보존

    # ==============================================================
    # SDK가 보낸 HTTP 요청을 모의 응답기로 처리하고 오류 원인을 출력
    # ==============================================================
    def handle(self, request: httpx2.Request) -> httpx2.Response:
        try:                                                                                                                    # 응답 변환 오류의 원인을 보존해 테스트 로그에 남김
            return self.respond(request)                                                                                        # 요청 경로와 본문에 맞는 테스트 응답 생성
        except Exception:                                                                                                       # 테스트용 응답 조립 오류도 숨기지 않고 기록
            traceback.print_exc()                                                                                               # SDK가 감싼 오류 대신 모의 응답 생성의 원인을 표시
            raise                                                                                                               # 원래 예외 종류와 실패 위치를 호출자에게 다시 전달

    # ==============================================================
    # OpenAI 요청의 실제 형식을 읽고 경로별 테스트 응답을 구성
    # ==============================================================
    def respond(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)                                                                                      # SDK가 직렬화한 요청 본문을 딕셔너리로 복원

        if request.url.path.endswith("/embeddings"):                                                                            # 임베딩 엔드포인트는 저장 벡터를 쓰는 별도 응답 형식
            self.calls.append("embedding")                                                                                      # 임베딩 요청 순서를 호출 기록에 남김
            data = [{"object": "embedding", "index": 0, "embedding": self.vector}]                                              # 실제 벡터 생성 대신 저장된 기존 벡터를 재사용
            return httpx2.Response(200, json={"object": "list", "data": data, "model": body["model"],
                                              "usage": {"prompt_tokens": 1, "total_tokens": 1}})                                # SDK가 인식하는 형식의 모의 성공 응답
        responses_api = request.url.path.endswith("/responses")                                                                 # SDK가 선택한 Responses API와 Chat API 형식을 구분
        assert responses_api or request.url.path.endswith("/chat/completions"), request.url.path                                # 두 SDK 요청 형식 외의 경로는 예상 밖 호출로 실패
        messages = body["input"] if responses_api else body["messages"]                                                         # API 종류별 요청 필드 차이를 공통 메시지 목록으로 맞춤
        texts = [item["content"] if isinstance(item["content"], str)
                 else "".join(part.get("text", "") for part in item["content"]) for item in messages]                           # 텍스트 배열 형식도 문자열로 합쳐 프롬프트 분석
        content = texts[1]                                                                                                      # 첫 메시지(system) 다음의 사용자 입력을 읽음
        tools = body.get("tools")                                                                                               # Tool 호출 여부에 따라 구조화 인자 또는 답변을 만든다
        name = (tools[0].get("name") or tools[0]["function"]["name"]) if tools else "answer"                                    # Tool 호출이면 Tool 이름, 일반 생성이면 answer로 기록
        self.calls.append(name)                                                                                                 # Agent 실행 흐름 검증에 사용할 호출 순서 저장
        self.prompts.setdefault(name, []).append("\n".join(texts[1:]))                                                          # 같은 이름의 입력 메시지를 호출 순서대로 누적
        self.systems.setdefault(name, []).append(texts[0])                                                                      # 해당 호출의 system 지시문도 같은 순서로 누적

        if name in self.failing:                                                                                                # 특정 Tool·Agent의 실패 복구 흐름을 시험하는 시나리오
            return httpx2.Response(500, json={"error": {"message": "mock failure"}})                                            # 실제 서비스에 HTTP 오류처럼 보이는 모의 결과 반환
        arguments = text = None                                                                                                 # 구조화 Tool 응답과 일반 답변은 둘 중 하나만 채운다

        if tools:                                                                                                               # SDK 요청이 Tool 실행을 요구하면 이름별 시험 응답을 선택
            # Tool 이름별 콜백으로 예측 가능한 JSON 인자를 만들며, 업무 코드의 검증 로직은 그대로 실행한다.
            values = {"QuestionAnalysis": lambda: self.analysis,                                                                # 질문 분석 Tool은 테스트가 지정한 기존 분석 자료를 재사용
                      "HsSelection": lambda: default_selection(content),
                      "QueryRewrite": lambda: {"query": "넓힌 검색 문장 화장품 조제품"},
                      "ChapterSelection": lambda: self.chapters,
                      "RuleStep": lambda: self.rule_step,
                      "Verdict": lambda: {"verdict": self.take(self.verdicts), "problems": ["모의 지적"]},
                      "ClaimVerdict": lambda: {"verdict": self.take(self.verdicts), "problems": ["모의 지적"]}}[name]()
            arguments = json.dumps(values, ensure_ascii=False)                                                                  # SDK가 읽을 Tool 인자를 JSON 문자열로 직렬화
        else:
            answer = self.take(self.answers)                                                                                    # 테스트가 지정한 다음 답변 또는 기본 생성 함수를 선택
            text = answer(content) if callable(answer) else answer                                                              # 함수형 응답이면 프롬프트를 전달하고 문자열이면 그대로 사용

        if responses_api:                                                                                                       # Responses API는 Chat Completions와 응답 봉투 구조가 다름
            output = ({"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": name,                                # Tool 호출 시 SDK가 기대하는 Responses API 출력 항목 구성
                       "arguments": arguments, "status": "completed"} if tools else
                      {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                       "content": [{"type": "output_text", "text": text, "annotations": []}]})
            return httpx2.Response(200, json={                                                                                  # 실제 네트워크 대신 SDK 호환 Responses 성공 자료 반환
                "id": "resp_mock", "object": "response", "created_at": 0, "model": body["model"],
                "status": "completed", "output": [output], "parallel_tool_calls": False, "tool_choice": "auto",
                "tools": [], "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                                       "input_tokens_details": {"cached_tokens": 0},
                                       "output_tokens_details": {"reasoning_tokens": 0}}})                                      # 실제 사용량이 아닌 테스트용 고정 usage 필드
        message = {"role": "assistant", "content": text}                                                                        # Chat Completions 규격의 assistant 메시지 구성

        if tools:                                                                                                               # Chat Completions Tool 호출 형식에만 tool_calls 필드 추가
            message["tool_calls"] = [{"id": "call_1", "type": "function",                                                       # Chat Completions Tool 호출 필드를 응답 메시지에 추가
                                      "function": {"name": name, "arguments": arguments}}]
        return httpx2.Response(200, json={                                                                                      # Chat Completions 클라이언트가 읽는 모의 성공 결과 반환
            "id": "mock", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}})

    # ==============================================================
    # 지정된 업무 모듈의 외부 경계를 monkeypatch로 모의 객체에 연결
    # ==============================================================
    def install(self, monkeypatch) -> None:
        # 입력: pytest monkeypatch Fixture
        # 부수 효과: 테스트 종료 시 pytest가 교체된 속성을 자동 복구
        from openai import OpenAI                                                                                               # HTTP 요청은 아래 MockTransport로 가로채는 실제 SDK Client 생성에 사용

        from trade_compliance_assistant.simple_project.controller import trade_controller                    # 요청 Controller의 OpenAI Client 생성 경계를 monkeypatch하기 위한 모듈
        from trade_compliance_assistant.simple_project.service.trade_guard_service import TradeGuardService  # 실제 Guardrails 대신 시험별 모의 판정을 연결할 Service 클래스

        # ==============================================================
        # 모의 HTTP transport를 사용하는 실제 SDK Client를 생성
        # ==============================================================
        def client(**options):
            return OpenAI(api_key="mock-key", http_client=httpx2.Client(transport=httpx2.MockTransport(self.handle)),
                          **options)                                                                                            # SDK 호출 규약은 유지하고 네트워크 전송만 메모리 응답으로 대체

        # ==============================================================
        # 설정별 input/output 차단 판정 하나를 기록하고 모의 결과 반환
        # ==============================================================
        def run_rails(guard, config_name, messages, rail_type):
            self.calls.append(f"guard:{config_name}:{rail_type.value}")                                                         # Guardrails 호출 지점과 순서를 LLM 호출 로그에 함께 기록
            return self.rails.get((config_name, rail_type.value))                                                               # 테스트가 지정한 rail만 반환하고 나머지는 차단 없음

        monkeypatch.setattr(trade_controller, "OpenAI", client)                                                                 # Controller의 Client 생성 경로에 모의 transport 연결
        monkeypatch.setattr(TradeGuardService, "run_rails", run_rails)                                                          # 실제 Guardrails 호출 지점을 시험별 모의 판정 함수로 바꿈
