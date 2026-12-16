"""외부 공식 관세율 조회 Provider 의 공통 인터페이스입니다. 국가별 Client 는 이 클래스를 구현합니다."""

import time
from abc import ABC, abstractmethod
from collections import deque
from threading import Lock

from .external_tariff_model import ExternalLookup


# ==============================================================
# 외부 관세율 Client 공통 인터페이스
# 국가별 Client 는 territory(Oracle 관세 영역 코드)와 provider_name 을 정하고 lookup 을 구현한다.
# lookup 은 예외를 밖으로 내지 않고 status 로 알린다 (실패해도 Oracle 답변을 유지하기 위함).
# ==============================================================
class ExternalTariffClient(ABC):
    """외부 공식 관세율 서비스 한 곳의 조회를 담당한다."""

    territory: str                                                          # 이 Client 가 맡는 Oracle 관세 영역 코드
    provider_name: str                                                      # 화면·로그에 쓰는 제공 기관 이름

    @abstractmethod
    def lookup(self, hs_code: str, origin: str | None = None) -> ExternalLookup:
        """hs_code(숫자만)를 조회한다. origin 은 질문에서 확인된 원산지 국가 코드이며 없으면 None."""


# ==============================================================
# 호출 제한기
# 최근 60초 안의 호출 수가 상한을 넘으면 허용하지 않는다. 서비스 하나가 하나를 공유한다.
# ==============================================================
class CallLimiter:
    """분당 호출 상한을 지키는 슬라이딩 윈도 제한기."""

    def __init__(self, max_calls_per_minute: int, clock=time.monotonic) -> None:
        self.max_calls = max_calls_per_minute                               # 분당 상한 (0 이하면 모두 거부)
        self.clock = clock                                                  # 시각 함수
        self.calls: deque[float] = deque()                                  # 최근 호출 시각
        self.lock = Lock()

    def acquire(self) -> bool:
        """호출해도 되면 기록하고 True, 상한이면 기록하지 않고 False."""

        with self.lock:
            now = self.clock()

            while self.calls and now - self.calls[0] >= 60:
                self.calls.popleft()

            if len(self.calls) >= self.max_calls:
                return False
            self.calls.append(now)
            return True
