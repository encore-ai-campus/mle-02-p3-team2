"""simple_project 시험에서 유료 호출을 대신하는 모의 응답 (사용자 승인, 2026-12-16).

바꾸는 것은 두 곳뿐이다. LangChain·LangGraph·Agent·SQL 은 실제 코드가 실행된다.
  - OpenAI HTTP 전송: 채팅(구조화 출력 포함)과 임베딩 응답을 만든다. 네트워크로 나가지 않는다.
  - Guardrails 판정(run_rails): 어느 검사가 걸렸는지만 정한다.
임베딩은 DB 에 저장돼 있는 청크 벡터 하나를 돌려준다.
"""

import json
import re
import traceback

import httpx2

DOC_ID = re.compile(r"^\[((?:CASE|RULE):\d+|TARIFF:[A-Z]+:\d{6})\]", re.M)
CANDIDATE = re.compile(r"^- [^\n]*?: (\d{4}\.\d{2}) ", re.M)


def default_answer(content: str) -> str:
    """근거 ID 와 HS 후보를 그대로 쓰는 답변 (코드 검사를 통과하는 형태)."""
    cited = "".join(f"[{doc_id}]" for doc_id in DOC_ID.findall(content)[:3])
    codes = list(dict.fromkeys(CANDIDATE.findall(content)))
    listed = f" 품목분류 번호 후보는 {', '.join(codes)} 입니다." if codes else ""
    return f"근거 자료에 따른 안내입니다. {cited}{listed}"


def default_selection(content: str) -> dict:
    goods = re.search(r"^구성품: (.+)$", content, re.M).group(1).split(", ")
    code = re.search(r"^(\d{6}):", content, re.M).group(1)
    entries = [int(value) for value in re.findall(r"연번 (\d+):", content)]     # 걸러 내는 것은 코드의 몫
    return {"candidates": [{"component": name, "hs6": code, "reason": "모의 선택", "entries": entries} for name in goods]}


class MockLLM:

    def __init__(self, vector: list[float]) -> None:
        self.vector = vector
        self.analysis: dict = {}                                   # QuestionAnalysis 응답
        self.verdicts: list[str] = ["supported"]                   # 순서대로 쓰고 마지막 값을 반복
        self.answers: list = [default_answer]                      # 문자열 또는 (근거) -> 문자열
        self.failing: set[str] = set()
        self.calls: list[str] = []
        self.prompts: dict[str, list[str]] = {}
        self.systems: dict[str, list[str]] = {}
        self.rails: dict[tuple[str, str], str] = {}                # (설정, input/output) -> 걸린 rail

    def fail(self, name: str) -> None:
        self.failing.add(name)

    def take(self, values: list):
        return values.pop(0) if len(values) > 1 else values[0]

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        try:
            return self.respond(request)
        except Exception:
            traceback.print_exc()                                   # SDK 는 연결 오류로만 알려 준다
            raise

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)

        if request.url.path.endswith("/embeddings"):
            self.calls.append("embedding")
            data = [{"object": "embedding", "index": 0, "embedding": self.vector}]
            return httpx2.Response(200, json={"object": "list", "data": data, "model": body["model"],
                                              "usage": {"prompt_tokens": 1, "total_tokens": 1}})
        responses_api = request.url.path.endswith("/responses")     # LangChain 이 모델에 따라 고른다
        assert responses_api or request.url.path.endswith("/chat/completions"), request.url.path
        messages = body["input"] if responses_api else body["messages"]
        texts = [item["content"] if isinstance(item["content"], str)
                 else "".join(part.get("text", "") for part in item["content"]) for item in messages]
        content = texts[1]                                          # 0 은 system 지시
        tools = body.get("tools")
        name = (tools[0].get("name") or tools[0]["function"]["name"]) if tools else "answer"
        self.calls.append(name)
        self.prompts.setdefault(name, []).append("\n".join(texts[1:]))
        self.systems.setdefault(name, []).append(texts[0])

        if name in self.failing:
            return httpx2.Response(500, json={"error": {"message": "mock failure"}})
        arguments = text = None

        if tools:
            values = {"QuestionAnalysis": lambda: self.analysis,
                      "HsSelection": lambda: default_selection(content),
                      "QueryRewrite": lambda: {"query": "넓힌 검색 문장 화장품 조제품"},
                      "Verdict": lambda: {"verdict": self.take(self.verdicts), "problems": ["모의 지적"]},
                      "ClaimVerdict": lambda: {"verdict": self.take(self.verdicts), "problems": ["모의 지적"]}}[name]()
            arguments = json.dumps(values, ensure_ascii=False)
        else:
            answer = self.take(self.answers)
            text = answer(content) if callable(answer) else answer

        if responses_api:
            output = ({"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": name,
                       "arguments": arguments, "status": "completed"} if tools else
                      {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                       "content": [{"type": "output_text", "text": text, "annotations": []}]})
            return httpx2.Response(200, json={
                "id": "resp_mock", "object": "response", "created_at": 0, "model": body["model"],
                "status": "completed", "output": [output], "parallel_tool_calls": False, "tool_choice": "auto",
                "tools": [], "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                                       "input_tokens_details": {"cached_tokens": 0},
                                       "output_tokens_details": {"reasoning_tokens": 0}}})
        message = {"role": "assistant", "content": text}

        if tools:
            message["tool_calls"] = [{"id": "call_1", "type": "function",
                                      "function": {"name": name, "arguments": arguments}}]
        return httpx2.Response(200, json={
            "id": "mock", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}})

    def install(self, monkeypatch) -> None:
        from openai import OpenAI

        from trade_compliance_assistant.simple_project import request_controller
        from trade_compliance_assistant.simple_project.trade_guard_service import TradeGuardService

        def client(**options):
            return OpenAI(api_key="mock-key", http_client=httpx2.Client(transport=httpx2.MockTransport(self.handle)),
                          **options)

        def run_rails(guard, config_name, messages, rail_type):
            self.calls.append(f"guard:{config_name}:{rail_type.value}")
            return self.rails.get((config_name, rail_type.value))

        monkeypatch.setattr(request_controller, "OpenAI", client)
        monkeypatch.setattr(TradeGuardService, "run_rails", run_rails)
