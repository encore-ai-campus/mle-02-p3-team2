"""스팀 게임 그래프 적재 도구(PostgreSQL 원천)의 명령줄 진입점입니다.

주의: Neo4j SG_ 그래프는 Oracle 버전과 공유합니다. --execute 는 같은 PK 노드를 PostgreSQL 값(임베딩 포함)으로 갱신하고,
--rebuild 는 Oracle 에서 적재한 SG_ 데이터를 지운 뒤 PostgreSQL 데이터만 다시 적재합니다.

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
  계획만 확인 (기본, DB 변경 없음):  uv run python -m steam_game_recommender_postgresql.tools.graph_load.game_graph_load_cli
  적재 검증 (읽기 전용):             ... game_graph_load_cli --verify [--baseline <이전 report.json>]
  MERGE 적재:                        ... game_graph_load_cli --execute --confirm-database <NEO4J_DATABASE 값>
  SG_ 삭제 후 전체 재구축:           ... game_graph_load_cli --rebuild --confirm-database <NEO4J_DATABASE 값>
"""

from __future__ import annotations                                                                               # 타입 힌트 지연 평가

import argparse                                                                                                  # 명령행 옵션 해석
import logging                                                                                                   # 터미널 로그 설정
import sys                                                                                                       # 표준출력·표준오류
from pathlib import Path                                                                                         # --baseline 경로 타입
from typing import Sequence                                                                                      # 인자 목록 타입

from common.query_log_config import QUERY_LOG_FORMAT                                          # 저장소 공통 로그 형식

from .game_graph_config import MODE_DRY_RUN, MODE_EXECUTE, MODE_REBUILD, MODE_VERIFY                             # 실행 모드 이름
from .game_graph_load_controller import GameGraphLoadController                                                  # 전체 실행 흐름
from .game_graph_model import GameGraphLoadError                                                                 # 적재 도구의 검증 예외

EXIT_OK = 0                                                                                                      # 성공
EXIT_ERROR = 1                                                                                                   # 정책 위반, 접속·변환 오류 등으로 중단
EXIT_PROBLEMS = 2                                                                                                # 실행은 끝났으나 검증·점검에서 문제가 발견됨


# ==============================================================
# 명령줄 인자 정의를 만들어 반환
# 모드 옵션(--verify, --execute, --rebuild)은 서로 함께 쓸 수 없고 아무것도 없으면 계획만 확인한다.
# ==============================================================
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PostgreSQL 스팀 업무 테이블을 Neo4j SG_ 그래프로 적재합니다.")                  # 옵션 해석기
    mode = parser.add_mutually_exclusive_group()                                                                 # 한 번에 하나의 모드만
    mode.add_argument(
        "--verify",
        action="store_true",                                                                                     # 옵션을 쓰면 True
        help="읽기 전용: 적재된 그래프가 원천과 같은지 검증"
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="MERGE 적재: 없는 노드·관계를 만들고 다른 속성만 갱신"
    )
    mode.add_argument(
        "--rebuild",
        action="store_true",
        help="스팀 SG_ 영역만 삭제한 뒤 전체 재적재 (카드 dp_ 등은 건드리지 않음)"
    )
    parser.add_argument(
        "--confirm-database",                                                                                    # 값은 args.confirm_database
        help="쓰기 모드 확인: NEO4J_DATABASE 환경변수와 같은 DB 이름을 직접 입력"
    )
    parser.add_argument(
        "--baseline",
        type=Path,                                                                                               # 문자열 대신 Path 객체로 받음
        help="--verify 에서 기존 프로젝트 데이터 불변을 비교할 이전 report.json"
    )
    return parser                                                                                                # 호출자가 parse_args 를 실행


# ==============================================================
# 인자에서 실행 모드를 결정
# ==============================================================
def resolve_mode(args: argparse.Namespace) -> str:

    if args.rebuild:                                                                                             # 모드 옵션은 최대 하나만 True
        return MODE_REBUILD

    if args.execute:
        return MODE_EXECUTE

    if args.verify:
        return MODE_VERIFY
    return MODE_DRY_RUN                                                                                          # 옵션이 없으면 DB 변경 없는 계획


# ==============================================================
# 실행 보고서의 핵심 내용을 터미널에 요약 출력 (접속 정보와 벡터·본문은 출력하지 않는다)
# ==============================================================
def print_summary(report: dict) -> None:
    print(f"모드: {report['mode']}  결과: {'성공' if report['ok'] else '문제 있음'}")                                      # 한 줄 결과
    print(f"실행 폴더(sql.log, cypher.log, report.json): {report['run_directory']}")                                 # 상세 기록 위치

    for label, node in report.get("load", {}).get("nodes", {}).items():                                          # load 가 없으면 빈 dict 라 반복 없음
        print(f"  노드 {label}: 원천 {node['source_count']} / INSERT {node['inserted']} / UPDATE {node['updated']}"
              f" / 변경 없음 {node['unchanged']} / Neo4j에만 있음 {node['graph_only_count']}")

    for rel_type, rel in report.get("load", {}).get("relationships", {}).items():                                # 관계 Type별 계획·결과
        print(f"  관계 {rel_type}: 원천 {rel['source_count']} / 누락 {rel['missing']} / 생성 {rel['created']}"
              f" / Neo4j에만 있음 {rel['graph_only_count']}")

    if "deleted" in report:                                                                                      # 재구축 모드에만 있는 항목
        print(f"  삭제(SG_ 영역): {report['deleted']}")

    for item in report.get("verification", []):                                                                  # 검증을 수행한 모드에만 값이 있음

        if not item["passed"]:                                                                                   # 실패 항목만 출력
            print(f"  검증 실패: {item['name']} 기대 {item['expected']} 실제 {item['actual']}")

    for problem in report["problems"]:                                                                           # 차단·실패 사유
        print(f"  문제: {problem}")


# ==============================================================
# 명령줄을 해석해 Controller 를 실행하고 종료 코드를 반환
# 입력: 인자 목록(None 이면 sys.argv) / 반환: 0 성공, 1 중단, 2 검증·점검 문제
# ==============================================================
def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)                                             # 업무 단계 로그를 터미널에 출력

    if hasattr(sys.stdout, "reconfigure"):                                                                       # 대체된 출력 객체에는 이 메서드가 없을 수 있음
        sys.stdout.reconfigure(encoding="utf-8")                                                                 # 한글 출력 깨짐 방지
    args = build_parser().parse_args(argv)                                                                       # 잘못된 인자는 argparse 가 종료
    mode = resolve_mode(args)                                                                                    # 실행 모드 결정

    try:
        report = GameGraphLoadController().run(
            mode,                                                                                                # 실행 모드
            args.confirm_database,                                                                               # 쓰기 확인용 DB 이름 (없으면 None)
            args.baseline                                                                                        # 이전 보고서 경로 (없으면 None)
        )
    except (GameGraphLoadError, PermissionError, ValueError) as error:                                           # 정책·검증 위반은 사유만 출력
        print(f"중단: {error}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as error:                                                                                   # 접속·드라이버 오류는 종류만 출력 (접속 정보 보호)
        print(f"중단: {type(error).__name__} (실행 폴더의 report.json 확인)", file=sys.stderr)
        return EXIT_ERROR
    print_summary(report)                                                                                        # 보고서 핵심만 터미널에 요약
    return EXIT_OK if report["ok"] else EXIT_PROBLEMS                                                            # 검증·점검 문제가 있으면 2


if __name__ == "__main__":                                                                                       # 모듈을 직접 실행했을 때만
    raise SystemExit(main())                                                                                     # main 의 반환값을 프로세스 종료 코드로
