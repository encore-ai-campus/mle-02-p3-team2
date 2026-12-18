"""Common 공용 이벤트 루프: 루프 재사용, 작업의 동시 실행, 타임아웃 취소, 요청별 contextvars 분리."""

import asyncio
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

import pytest

from common.background_loop import run_in_background_loop

REQUEST = contextvars.ContextVar("request")


async def where() -> tuple:
    return asyncio.get_running_loop(), threading.current_thread()


def test_every_call_uses_the_same_loop_and_thread():
    with ThreadPoolExecutor(max_workers=4) as pool:
        found = set(pool.map(lambda _: run_in_background_loop(where(), 5), range(12)))
    assert len(found) == 1
    assert found.pop()[1] is not threading.current_thread()


def test_calls_run_concurrently_and_keep_their_own_context():
    async def read_later() -> str:
        await asyncio.sleep(0.5)
        return REQUEST.get()

    def call(name: str) -> str:
        REQUEST.set(name)
        return run_in_background_loop(read_later(), 5)

    names = [f"request-{number}" for number in range(8)]
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        assert list(pool.map(call, names)) == names
    assert perf_counter() - started < 2                       # 차례로 실행하면 4초


def test_timeout_cancels_the_task():
    cancelled = threading.Event()

    async def never_ends() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    with pytest.raises(TimeoutError):
        run_in_background_loop(never_ends(), 0.2)
    assert cancelled.wait(2)
    assert run_in_background_loop(where(), 5)                 # 루프는 계속 쓸 수 있다


def test_error_reaches_the_caller():
    async def fail() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        run_in_background_loop(fail(), 5)
