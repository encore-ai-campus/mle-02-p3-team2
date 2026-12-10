"""동기 코드에서 비동기 라이브러리를 실행하는 프로세스 공용 이벤트 루프.

비동기 HTTP 클라이언트를 전역으로 재사용하는 라이브러리(NeMo Guardrails)는 요청 스레드마다 다른 이벤트 루프에서
실행하면 동시 요청이 전송 타임아웃으로 실패한다. 루프 하나를 전용 스레드에서 계속 돌리고, 모든 요청 스레드가
여기에 작업을 맡긴다. 맡긴 작업끼리는 루프 안에서 동시에 진행된다.

루프와 스레드는 이 모듈을 처음 import 할 때 하나만 만들고, daemon 스레드라서 프로세스와 함께 끝난다.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

_loop = asyncio.new_event_loop()
threading.Thread(target=_loop.run_forever, name="background-loop", daemon=True).start()


def run_in_background_loop(coroutine: Coroutine[Any, Any, T], timeout: float) -> T:
    """coroutine 을 공용 루프에서 실행하고 결과를 돌려준다. timeout 초를 넘기면 작업을 취소하고 TimeoutError.

    호출한 스레드의 contextvars(Trace·요청 ID)는 작업에 그대로 전달된다.
    """
    future = asyncio.run_coroutine_threadsafe(asyncio.wait_for(coroutine, timeout), _loop)
    try:
        return future.result()
    finally:
        future.cancel()  # 끝난 작업에는 영향이 없고, 기다리던 스레드가 중단되면 작업도 취소한다
