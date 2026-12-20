"""골든셋 구축 도구의 읽기 전용 데이터 접근: Oracle(기준 원천)과 Neo4j(관계 대조).

Oracle 은 Common OracleDbSession 을 ACADEMY_USER 로 read_only 로 열고, Neo4j 는 읽기 접근 모드의 트랜잭션만 쓴다.
SQL·Cypher 는 같은 이름의 .sql·.cypher 파일에 있으며 값은 모두 바인드로 넘긴다. 데이터와 스키마를 바꾸는 문장은 이 파일에 없다.
"""

import re                                                                                                # Cypher 파일의 // name: 블록 분리
from pathlib import Path                                                                                 # Mapper 파일 경로

from neo4j import READ_ACCESS, Driver                                                                    # 읽기 전용 접근 모드와 드라이버 자료형

from ..simple.repository.trade_repository import create_session                                          # Oracle 읽기 전용 세션 생성 (ACADEMY_USER 검증 포함)
from ..simple_graph.repository.trade_repository import create_driver                                     # Neo4j 드라이버 생성 (TLS 검증 유지)

HERE = Path(__file__).parent                                                                             # 이 파일과 같은 폴더의 Mapper 파일 위치
CYPHER_FILE = HERE / "golden_dataset_repository.cypher"                                                  # Neo4j 조회 문장 파일
NAMESPACE = "golden_dataset_repository"                                                                  # SQL Mapper 의 호출 ID 접두어


# ==============================================================
# Cypher 파일을 // name: 블록으로 나눠 이름 -> 문장 사전으로 만든다.
# ==============================================================
def load_cypher(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")                                                              # 한 번만 읽어 블록으로 나눔
    blocks: dict[str, str] = {}                                                                          # 이름별 Cypher 문장
    parts = re.split(r"^// name: (\w+)\s*$", text, flags=re.MULTILINE)                                   # [머리말, 이름, 본문, 이름, 본문, ...]

    for name, body in zip(parts[1::2], parts[2::2]):                                                     # 이름과 본문 쌍을 차례로 처리
        lines = [line for line in body.splitlines() if not line.startswith("//")]                        # 설명 주석 줄은 문장에서 제외
        blocks[name] = "\n".join(lines).strip()                                                          # 앞뒤 공백을 정리한 실행 문장
    return blocks


# ==============================================================
# 골든셋 구축 전용 읽기 Repository. 사용이 끝나면 close() 로 연결을 닫는다.
# ==============================================================
class GoldenDatasetRepository:
    """Oracle SQL Mapper 와 Neo4j Cypher 를 읽기 전용으로 실행한다."""

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    oracle: object | None                                                                                    # 첫 Oracle 조회에서 만든 읽기 전용 세션
    driver: Driver | None                                                                                    # 첫 Neo4j 조회에서 만든 드라이버
    database: str                                                                                            # Neo4j 대상 데이터베이스 이름
    cypher: dict[str, str]                                                                                   # 이름별 Cypher 문장

    def __init__(self) -> None:
        self.oracle = None                                                                               # 첫 조회 전에는 접속하지 않음
        self.driver = None                                                                               # Neo4j 는 관계 대조를 요청할 때만 연결
        self.database = ""                                                                               # 드라이버 생성 때 채움
        self.cypher = load_cypher(CYPHER_FILE)                                                           # 파일 읽기뿐이라 접속 없이 준비

    # ==============================================================
    # Oracle SQL Mapper 문장 하나를 읽기 전용으로 실행해 행 목록으로 반환
    # ==============================================================
    def sql(self, name: str, parameters: dict | None = None) -> list[dict]:

        if self.oracle is None:                                                                          # 최초 조회에서 세션을 연다
            self.oracle = create_session(HERE)                                                           # read_only·ADMIN 금지·세션 사용자 확인이 켜진 세션
        return self.oracle.select_list(f"{NAMESPACE}.{name}", parameters or {})                          # Mapper 이름과 바인드로 조회

    # ==============================================================
    # Neo4j Cypher 문장 하나를 읽기 전용 트랜잭션으로 실행해 행 목록으로 반환
    # ==============================================================
    def graph(self, name: str, parameters: dict | None = None) -> list[dict]:

        if self.driver is None:                                                                          # 최초 조회에서 드라이버를 만든다
            self.driver, self.database = create_driver()                                                 # TLS 검증과 대기 시간 제한이 적용된 드라이버
        query = self.cypher[name]                                                                        # 고정 Cypher 문장
        values = parameters or {}                                                                        # 바인드 값 (없으면 빈 dict)

        with self.driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:    # 읽기 전용 세션 (쓰기 문장은 서버가 거부한다)
            return session.execute_read(lambda tx: [dict(record) for record in tx.run(query, values)])   # 모든 행을 dict 로 읽어 반환

    # ==============================================================
    # 연결을 닫는다. 열지 않은 연결은 건너뛴다.
    # ==============================================================
    def close(self) -> None:

        if self.driver is not None:                                                                      # Neo4j 연결이 있으면 닫음
            self.driver.close()                                                                          # 연결 풀 종료
            self.driver = None                                                                           # 닫힌 연결 재사용 방지

        if self.oracle is not None:                                                                      # Oracle 세션이 있으면 닫음
            self.oracle.close()                                                                          # 세션 종료
            self.oracle = None                                                                           # 닫힌 세션 재사용 방지
