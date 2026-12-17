"""외부 공식 관세율 조회 Provider 의 공통 인터페이스입니다. 국가별 Client 는 이 클래스를 구현합니다."""

import time                                                                       # 시스템 시각 조정에 영향을 받지 않는 경과 시간의 기준
from abc import ABC, abstractmethod                                               # 하위 Client가 구현할 추상 메서드 계약
from collections import deque                                                     # 가장 오래된 호출 시각을 앞에서 제거할 양방향 큐
from collections.abc import Callable                                              # 시간 함수를 인자로 받기 위한 함수 형
from threading import Lock                                                        # 동시에 호출 한도를 확인할 때 큐 수정 순서를 보호

from ..model.external_tariff_model import ExternalLookup                          # 외부 응답의 관세율·출처·실패 상태를 표현할 자료형


# ==============================================================
# 외부 관세율 Client 공통 인터페이스
# 국가별 Client 는 territory(Oracle 관세 영역 코드)와 provider_name 을 정하고 lookup 을 구현한다.
# lookup 은 예외를 밖으로 내지 않고 status 로 알린다 (실패해도 Oracle 답변을 유지하기 위함).
# region 적용 범위
# 이 인터페이스는 보존 중인 초안이며 현재 Oracle Workflow에서 사용하지 않는다.
# endregion
# ==============================================================
class ExternalTariffClient(ABC):
    """외부 공식 관세율 서비스 한 곳의 조회를 담당한다."""

    territory: str                                                                # 이 Client 가 맡는 Oracle 관세 영역 코드
    provider_name: str                                                            # 화면·로그에 쓰는 제공 기관 이름

                                                                                  # ==============================================================
                                                                                  # 국가별 구현이 품목번호와 선택적 원산지를 받아 조회 상태와 출처를 반환하도록 계약을 정의
                                                                                  # ==============================================================
    @abstractmethod
    def lookup(self, hs_code: str, origin: str | None = None) -> ExternalLookup:
        """hs_code(숫자만)를 조회한다. origin 은 질문에서 확인된 원산지 국가 코드이며 없으면 None."""


# ==============================================================
# 호출 제한기
# 최근 60초 안의 호출 수가 상한을 넘으면 허용하지 않는다. 서비스 하나가 하나를 공유한다.
# ==============================================================
class CallLimiter:
    """분당 호출 상한을 지키는 슬라이딩 윈도 제한기."""

                                                                                  # ==============================================================
                                                                                  # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
                                                                                  # ==============================================================
    max_calls: int                                                                # 최근 60초 구간에 허용할 호출 수
    calls: deque[float]                                                           # 슬라이딩 윈도 안에 남은 호출의 단조 시각

                                                                                  # ==============================================================
                                                                                  # 호출 상한과 시각 함수를 받고 최근 요청 시각 큐와 잠금을 생성
                                                                                  # ==============================================================
    def __init__(self, max_calls_per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_calls = max_calls_per_minute                                     # 분당 상한 (0 이하면 모두 거부)
        self.clock = clock                                                        # 시각 함수
        self.calls: deque[float] = deque()                                        # 최근 호출 시각
        self.lock = Lock()                                                        # 잔여 한도 검사와 새 호출 시각 추가를 한 임계 구역으로 묶음

                                                                                  # ==============================================================
                                                                                  # 최근 60초 내 호출 횟수로 새 호출을 허용할지 결정하고 허용 시 시각을 기록
                                                                                  # ==============================================================
    def acquire(self) -> bool:
        """호출해도 되면 기록하고 True, 상한이면 기록하지 않고 False."""

        with self.lock:                                                           # 잠금은 블록에 들어갈 때 획득하고 반환이나 예외 때에도 해제
            now = self.clock()                                                    # 호출 제한 검사에 사용할 현재 시각을 주입된 시계에서 읽음

            while self.calls and now - self.calls[0] >= 60:                       # 큐가 비어 있지 않을 때만 첫 시각을 읽어 60초 창 밖인지 판단
                self.calls.popleft()                                              # 창을 벗어난 가장 오래된 호출 기록부터 제거

            if len(self.calls) >= self.max_calls:                                 # 남은 기록이 상한 이상이면 새 호출 시각을 추가하지 않음
                return False                                                      # 한도 초과 호출은 기록하지 않고 거부
            self.calls.append(now)                                                # 허용 여부를 결정한 현재 시각을 기록
            return True                                                           # 현재 요청이 분당 한도 안에 들어 허용됨을 알림
