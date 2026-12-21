"""질문 한 건으로 품목분류·관세 Multi-Agent RAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_project.main "질문"
  uv run python -m trade_compliance_assistant.simple_project.main "질문" --search-only
  uv run python -m trade_compliance_assistant.simple_project.main --sources    # 데이터 출처·이용 조건 (API·DB 호출 없음)
검색 전용에서도 안전성 검사·질문 분석·임베딩은 OpenAI API 로 실행합니다.
"""

import argparse                                                                                     # 위치 인자 질문과 선택 플래그를 파싱
import sys                                                                                          # 터미널 출력 인코딩을 UTF-8로 설정

from common.query_log_config import configure_terminal_logging, load_project_environment   # 공통 환경 설정 로딩과 요청 로그 형식

from .config import DATA_SOURCE_FOOTER, DATA_SOURCE_NOTICE                                          # 데이터 출처·이용 조건 안내
from .controller.trade_controller import answer_trade_question                                      # CLI와 Streamlit이 공유하는 단일 질문 진입점

APP_LOGGERS = ("trade_compliance_assistant",)


# ==============================================================
# CLI 인자를 읽어 단일 질문을 실행하고 응답 및 근거를 터미널에 표시
# --search-only는 답변·검증 단계를 건너뛰는 요청 옵션이다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="품목분류·관세 Multi-Agent RAG")                         # CLI 질문 위치 인자와 실행 모드를 등록할 파서 생성
    parser.add_argument("question", nargs="?", help="질문")                                           # 출처만 볼 때는 질문을 생략할 수 있음
    parser.add_argument("--sources", action="store_true", help="데이터 출처·이용 조건·지원 범위 출력")             # API·DB 호출 없이 안내만 출력
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")               # 플래그가 있으면 답변 생성 단계를 생략하는 불리언 옵션
    parser.add_argument("--confirm-chapter", action="append", default=[], help="맞다고 고른 류 2자리(여러 번 가능)")  # 규정 단계 류 확정
    parser.add_argument("--reject-chapter", action="append", default=[], help="아니라고 고른 류 2자리(여러 번 가능)")  # 규정 단계 류 제외
    parser.add_argument("--fact", action="append", default=[], help="갈림 질문에 답한 사실 문장(여러 번 가능)")     # 사용자 답 사실
    args = parser.parse_args()                                                                      # 질문 문자열과 검색 전용 플래그를 속성으로 받음
    sys.stdout.reconfigure(encoding="utf-8")                                                        # 한글 출력 인코딩 지정

    if args.sources:                                                                                # 출처 확인 요청
        print(DATA_SOURCE_NOTICE.replace("**", "").strip())                                         # Markdown 강조 표시를 빼고 출력
        return                                                                                      # 질문 실행 없이 종료

    if not args.question:                                                                           # 출처 확인이 아니면 질문이 필요
        parser.error("질문을 입력하세요")                                                                   # 사용법과 함께 종료

    load_project_environment()                                                                      # 저장소 루트와 사용자 환경에서 프로젝트 설정을 읽음
    configure_terminal_logging(APP_LOGGERS)                                                         # 요청·Agent 로그를 공통 형식으로 터미널에 출력
    choices = {"confirmed_chapters": args.confirm_chapter, "rejected_chapters": args.reject_chapter, "facts": args.fact}  # 앞 결과를 보고 고른 답(없으면 빈 목록)
    result = answer_trade_question(args.question, search_only=args.search_only, choices=choices)    # CLI가 Oracle이나 Agent를 직접 호출하지 않고 Controller에 위임
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")                         # 끝 상태와 실제 방문한 Node 순서를 출력

    for title, group in grouped(result["documents"]):                                               # 근거 ID와 제목을 출력해 사용자 답변의 인용을 확인
        print(f"  [{', '.join(doc['id'] for doc in group)}] {title} - {group[0]['source']['title']}")  # 답변에 제공된 근거 ID·제목·공식 원천 표시

    for item in result["restrictions"]:                                                             # 정책이 사용을 막은 항목마다 사유를 표시
        print(f"사용 제한: {item['message']}")                                                          # 데이터 사용 정책으로 공개하지 않은 자료의 이유 출력

    for gap in result["gaps"]:                                                                      # 검색과 정형 조회가 확인하지 못한 항목을 한 줄씩 표시
        print(f"확인하지 못함: {gap}")                                                                    # 답변에서 다루지 못한 범위를 사용자에게 알림

    if result.get("answer"):                                                                        # 검색 전용이면 없을 수 있는 답변을 존재할 때만 출력
        print("\n" + result["answer"])                                                              # 검색 근거를 바탕으로 생성된 최종 답변을 터미널에 출력

    print_rule_path(result)                                                                         # 규정 단계 경로·등급·갈림 질문(규정 단계를 쓴 실행만)

    for notice in result["notices"]:                                                                # 자료 이용 조건과 기준 판본 안내 표시
        print(f"※ {notice}")                                                                        # 본문 답변과 구분되는 안내 표시로 출력
    print(f"\n{DATA_SOURCE_FOOTER}")                                                                # 결과 뒤에 출처 표시


# ==============================================================
# 근거 문서를 제목별로 묶음: 규정은 같은 주 단위의 청크를 한 묶음으로, 나머지는 문서 하나씩 (순서 유지)
# ==============================================================
def grouped(documents: list) -> list[tuple[str, list]]:
    groups: dict[str, list] = {}                                                                    # {묶음 키: 문서 목록}

    for doc in documents:
        groups.setdefault(doc["title"] if doc["kind"] == "rule" else doc["id"], []).append(doc)
    return [(items[0]["title"], items) for items in groups.values()]


# ==============================================================
# 규정 단계 경로와 다시 물을 때 쓸 옵션을 출력
# ==============================================================
def print_rule_path(result: dict) -> None:
    path = result.get("rule_path")                                                                  # 규정 단계를 안 쓴 실행이면 None

    if not path:
        return
    print(f"\n[분류 경로 - 관세율표 규정 단계] 근거 등급 {result.get('badge') or '보류'}")                            # 제목과 답변 전체 배지

    for row in path["chapters"]:                                                                    # 류와 주 판단
        quote = f" / 주: {row['note_quote']}" if row["note_quote"] else ""
        print(f"  제{int(row['chapter'])}류 {row['name']} [{row['status']}] {row['reason']}{quote}")

    for row in path["headings"]:                                                                    # 고른 호
        print(f"  {row['heading']}호 {row['name']} ({row['component'] or '물품'}) {row['reason']}")

    for item in result.get("hs_candidates") or []:                                                  # 후보와 근거 등급
        grade = f" [근거 등급 {item['grade']}] {item.get('grade_reason', '')}" if item.get("grade") else ""
        print(f"  후보 {item['component']}: {item['hs6']} {item['name']}{grade}")

    for row in path["questions"]:                                                                   # 갈림 질문과 다시 묻는 방법
        print(f"  {row['id']} {row['question']}")
        print(f"     예 → --fact \"{row['yes_fact']}\"   아니요 → --fact \"{row['no_fact']}\"")
    print("  류가 틀리면 --reject-chapter 류2자리, 맞으면 --confirm-chapter 류2자리 를 붙여 같은 질문을 다시 실행하세요.")


if __name__ == "__main__":                                                                          # python -m으로 시작할 때만 인자 파싱 실행
    main()                                                                                          # 모듈을 직접 실행한 경우 CLI 진입 함수를 호출
