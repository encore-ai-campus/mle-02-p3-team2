"""질문 한 건으로 품목분류·관세 Multi-Agent GraphRAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_project_graph.main "질문"
  uv run python -m trade_compliance_assistant.simple_project_graph.main "질문" --search-only
  uv run python -m trade_compliance_assistant.simple_project_graph.main --sources    # 데이터 출처·이용 조건 (API·DB 호출 없음)
검색 전용에서도 안전성 검사·질문 분석·임베딩은 OpenAI API 로 실행합니다.
"""

import argparse                                                                                        # 위치 인자 질문과 선택 플래그를 파싱
import sys                                                                                             # 터미널 출력 인코딩을 UTF-8로 설정

from common.query_log_config import configure_terminal_logging, load_project_environment      # 공통 환경 설정 로딩과 요청 로그 형식

from .config import DATA_SOURCE_FOOTER, DATA_SOURCE_NOTICE                                             # 데이터 출처·이용 조건 안내
from .controller.trade_graph_controller import answer_trade_graph_question                             # CLI와 Streamlit이 사용하는 단일 질문 처리 진입점

APP_LOGGERS = ("trade_compliance_assistant",)


# ==============================================================
# 질문과 검색 전용 인자를 읽고 GraphRAG 요청의 결과를 터미널에 출력
# 결정 근거·탐색 상태와 경로·사용 정책 제한·답변을 보여 주며 요청 ID로 쿼리 로그를 찾을 수 있다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="품목분류·관세 Multi-Agent GraphRAG")                       # 터미널 인자 정의를 모을 argparse 파서 생성
    parser.add_argument("question", nargs="?", help="질문")                                              # 출처만 볼 때는 질문을 생략할 수 있음
    parser.add_argument("--sources", action="store_true", help="데이터 출처·이용 조건·지원 범위 출력")                # API·DB 호출 없이 안내만 출력
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")                  # 옵션 존재 여부를 bool로 받아 검색만 수행하도록 지정
    parser.add_argument("--confirm-chapter", action="append", default=[], help="맞다고 고른 류 2자리(여러 번 가능)")  # 규정 단계 류 확정
    parser.add_argument("--reject-chapter", action="append", default=[], help="아니라고 고른 류 2자리(여러 번 가능)")  # 규정 단계 류 제외
    parser.add_argument("--fact", action="append", default=[], help="갈림 질문에 답한 사실 문장(여러 번 가능)")        # 사용자 답 사실
    args = parser.parse_args()                                                                         # 위치 인자와 --search-only 옵션의 타입을 argparse가 처리
    sys.stdout.reconfigure(encoding="utf-8")                                                           # 한글 출력 인코딩 지정

    if args.sources:                                                                                   # 출처 확인 요청
        print(DATA_SOURCE_NOTICE.replace("**", "").strip())                                            # Markdown 강조 표시를 빼고 출력
        return                                                                                         # 질문 실행 없이 종료

    if not args.question:                                                                              # 출처 확인이 아니면 질문이 필요
        parser.error("질문을 입력하세요")                                                                      # 사용법과 함께 종료

    load_project_environment()                                                                         # Neo4j·모델 설정을 요청 처리 전에 환경에서 로딩
    configure_terminal_logging(APP_LOGGERS)                                                            # 요청 ID와 실행 단계가 포함된 공통 로그 형식 적용
    choices = {"confirmed_chapters": args.confirm_chapter, "rejected_chapters": args.reject_chapter, "facts": args.fact}  # 앞 결과를 보고 고른 답(없으면 빈 목록)
    result = answer_trade_graph_question(args.question, search_only=args.search_only, choices=choices)  # CLI가 직접 검색을 호출하지 않고 Controller를 통해 Workflow 실행
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")                            # 종료 상태와 LangGraph에서 실제 밟은 단계를 출력

    for title, group in grouped(result["documents"]):                                                  # Neo4j 원문과 관세율 근거를 ID·제목·출처로 출력
        print(f"  [{', '.join(doc['id'] for doc in group)}] {title} - {group[0]['source']['title']}")  # 검색 결과에 연결된 원문 식별자와 출처를 한 행으로 표시

    if result.get("graph"):                                                                            # 실행 결과에서 그래프가 공개 가능한 상태인 경우 탐색 정보 출력
        print(f"[그래프 탐색] 상태 {result['graph']['status']} · 시작 연번 {result['graph']['start_entries']}")   # 결과에서 공개된 탐색 상태와 출발 결정을 표시

        for step in result["graph"]["traversals"]:
            print(f"  {step['label']}: {len(step['paths'])}건 {step.get('skipped', '')}")               # 탐색별 경로 수와 시작 정보 부족으로 생략된 이유 표시

            for path in step["paths"][:5]:                                                             # 터미널에는 탐색당 다섯 경로까지만 출력하고 근거 ID 유무를 표시
                print(f"    {path['text']}  [{path['evidence_id'] or '근거로 읽지 않음'}]")                   # 그래프 관계 경로와 Neo4j 원문 확보 여부를 함께 표시

    for item in result["restrictions"]:                                                                # 사용 정책이 제한한 원천의 안내 문장 출력
        print(f"사용 제한: {item['message']}")                                                             # 자료를 답변 근거로 쓰지 않은 이유를 표시

    for gap in result["gaps"]:                                                                         # 계획했으나 확인할 수 없었던 자료·탐색 항목 순회
        print(f"확인하지 못함: {gap}")                                                                       # 실패·미확인 사유를 답변과 분리해 출력

    if result.get("answer"):                                                                           # 검색 전용 요청처럼 답변이 생략된 경우 출력하지 않음
        print("\n" + result["answer"])                                                                 # Controller가 결정한 답변 또는 보류 안내 출력

    print_rule_path(result)                                                                            # 규정 단계 경로·등급·갈림 질문(규정 단계를 쓴 실행만)

    for notice in result["notices"]:
        print(f"※ {notice}")                                                                           # Neo4j 원문·사용 정책과 관련된 주의 문구 표시
    print(f"REQUEST_ID: {result['request_id']}")                                                       # SQL·Cypher 로그 및 Langfuse 추적을 찾을 요청 식별자 출력
    print(f"\n{DATA_SOURCE_FOOTER}")                                                                   # 결과 뒤에 출처 표시


# ==============================================================
# 근거 문서를 제목별로 묶음: 규정은 같은 주 단위의 청크를 한 묶음으로, 나머지는 문서 하나씩 (순서 유지)
# ==============================================================
def grouped(documents: list) -> list[tuple[str, list]]:
    groups: dict[str, list] = {}                                                                       # {묶음 키: 문서 목록}

    for doc in documents:
        groups.setdefault(doc["title"] if doc["kind"] == "rule" else doc["id"], []).append(doc)
    return [(items[0]["title"], items) for items in groups.values()]


# ==============================================================
# 규정 단계 경로와 다시 물을 때 쓸 옵션을 출력
# ==============================================================
def print_rule_path(result: dict) -> None:
    path = result.get("rule_path")                                                                     # 규정 단계를 안 쓴 실행이면 None

    if not path:
        return
    print(f"\n[분류 경로 - 관세율표 규정 단계] 근거 등급 {result.get('badge') or '보류'}")                               # 제목과 답변 전체 배지

    for row in path["chapters"]:                                                                       # 류와 주 판단
        quote = f" / 주: {row['note_quote']}" if row["note_quote"] else ""
        print(f"  제{int(row['chapter'])}류 {row['name']} [{row['status']}] {row['reason']}{quote}")

    for row in path["headings"]:                                                                       # 고른 호
        print(f"  {row['heading']}호 {row['name']} ({row['component'] or '물품'}) {row['reason']}")

    for item in result.get("hs_candidates") or []:                                                     # 후보와 근거 등급
        grade = f" [근거 등급 {item['grade']}] {item.get('grade_reason', '')}" if item.get("grade") else ""
        print(f"  후보 {item['component']}: {item['hs6']} {item['name']}{grade}")

    for row in path["questions"]:                                                                      # 갈림 질문과 다시 묻는 방법
        print(f"  {row['id']} {row['question']}")
        print(f"     예 → --fact \"{row['yes_fact']}\"   아니요 → --fact \"{row['no_fact']}\"")
    print("  류가 틀리면 --reject-chapter 류2자리, 맞으면 --confirm-chapter 류2자리 를 붙여 같은 질문을 다시 실행하세요.")


if __name__ == "__main__":                                                                             # python -m으로 실행할 때만 터미널 인자 파싱
    main()                                                                                             # import 시에는 실행하지 않고 CLI 진입점에서만 main 호출
