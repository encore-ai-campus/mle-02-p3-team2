"""Cypher 파일의 문장을 순서대로 실행하고 결과·시간을 출력한다. (시험 인덱스 생성·확인·삭제용)

사용: uv run python database/neo4j/trade_compliance_assistant/run_cypher.py <파일> [--write]
--write 가 없으면 읽기 전용 세션으로만 실행한다. 문장은 세미콜론으로 구분하며 // 로 시작하는 줄은 주석이다.
연결 정보는 저장소 .env 를 Common 의 create_neo4j_driver 로 읽는다(출력하지 않는다).
"""

import argparse                                      # 인자 처리
import os                                            # 데이터베이스 이름
import sys                                           # 경로 설정
import time                                          # 실행 시간
from pathlib import Path                             # 파일 경로

ROOT = Path(__file__).resolve().parents[3]           # 저장소 루트
sys.path.insert(0, str(ROOT / "src"))                # common 패키지 경로

from common.neo4j_connection import create_neo4j_driver  # noqa: E402  Common 드라이버 생성


def statements(path: Path) -> list[str]:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("//")]   # 주석 제거
    return [text.strip() for text in "\n".join(lines).split(";") if text.strip()]                                  # 세미콜론 단위 문장


def main() -> None:
    parser = argparse.ArgumentParser()               # 인자 정의
    parser.add_argument("file")                      # 실행할 Cypher 파일
    parser.add_argument("--write", action="store_true")  # 쓰기 모드(인덱스 생성·삭제)
    args = parser.parse_args()                       # 인자 해석
    driver = create_neo4j_driver()                   # .env 기반 드라이버
    database = os.getenv("NEO4J_DATABASE") or None   # 지정이 없으면 기본 데이터베이스
    try:
        for text in statements(Path(args.file)):     # 문장별 실행
            started = time.perf_counter()            # 시작 시각
            with driver.session(database=database) as session:
                if args.write:                           # 쓰기 모드: 인덱스 생성·삭제
                    rows = [r.data() for r in session.run(text)]   # 문장 실행과 결과 행
                else:                                    # 읽기 전용 모드
                    rows = session.execute_read(lambda tx: [r.data() for r in tx.run(text)])   # 읽기 트랜잭션으로만 실행
            print(f"[{round((time.perf_counter() - started) * 1000)} ms] {text.splitlines()[0][:80]}")   # 문장 첫 줄과 시간
            for row in rows[:10]:
                print("   ", row)
    finally:
        driver.close()                               # 접속 종료


if __name__ == "__main__":
    main()
