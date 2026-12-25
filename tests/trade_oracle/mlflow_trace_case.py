"""추적 모드 하나를 새 프로세스에서 실행하고 결과를 JSON 으로 출력 (test_trade_mlflow_trace.py 가 호출). 모델·DB 호출 없음."""

import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from importlib import import_module

from langfuse import get_client

BASE = f"trade_compliance_assistant.{sys.argv[1]}"
tracing, mlflow_trace = import_module(f"{BASE}.tracing"), import_module(f"{BASE}.mlflow_trace")
REQUEST_ID = f"REQ-{uuid.uuid4().hex[:8]}"
SECRET = "password=hidden-value 홍길동 고객"
langfuse_spans: list[str] = []


class Counter:
    """Langfuse SDK 가 끝낸 구간의 이름만 셈 (보내지 않음)."""

    def on_start(self, span, parent_context=None) -> None: ...

    def _on_ending(self, span) -> None: ...

    def on_end(self, span) -> None:
        langfuse_spans.append(span.name)

    def shutdown(self) -> None: ...

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


@tracing.traced("search", as_type="retriever")
def search(count: int) -> list[dict]:
    mlflow_trace.done("neo4j.select_item_names", "retriever", 0.2, result_count=count)
    return [{"id": f"DOC-{number}", "text": SECRET} for number in range(count)]


@tracing.traced("answer", as_type="agent")
def answer() -> str:
    mlflow_trace.done("answer_generation", "llm", 0.3, (100, 20), model="gpt-6-luna")
    tracing.note_span({"verdict": "PASS", "reason": SECRET})
    return SECRET


@tracing.traced("broken", as_type="chain")
def broken() -> None:
    raise ValueError(SECRET)


@tracing.trace_request
def request(question: str) -> str:
    tracing.describe_request(REQUEST_ID, search_only=False, technique=SECRET)

    with ThreadPoolExecutor(1) as pool:
        pool.submit(copy_context().run, search, 2).result()
    try:
        broken()
    except ValueError:
        pass
    return answer()


if tracing.TRACING_ON:
    get_client()._resources.tracer_provider.add_span_processor(Counter())
started = time.perf_counter()
reply = request(SECRET)
took = time.perf_counter() - started
found: dict = {"reply_ok": reply == SECRET, "seconds": round(took, 2), "langfuse": sorted(langfuse_spans), "mlflow_loaded": "mlflow" in sys.modules,
               "mlflow": [], "leak": False}

if mlflow := mlflow_trace.client():
    mlflow_trace.flush()
    time.sleep(1)
    traces = [trace for trace in mlflow.search_traces(return_type="list", max_results=10) if trace.info.tags.get("request_id") == REQUEST_ID]
    found["traces"] = len(traces)
    names: dict = {span.span_id: span.name for trace in traces for span in trace.data.spans}
    found["mlflow"] = [[span.name, span.span_type, names.get(span.parent_id), str(span.status.status_code).split(".")[-1]]
                       for span in (traces[0].data.spans if traces else [])]
    whole: str = "".join(trace.to_json() for trace in traces)
    found["leak"] = any(word in whole for word in ("hidden-value", "홍길동", "고객"))
    found["tokens"] = traces[0].info.token_usage if traces else None
    found["metadata"] = {**traces[0].info.trace_metadata, **traces[0].info.tags} if traces else {}
print("RESULT " + json.dumps(found, ensure_ascii=False))
