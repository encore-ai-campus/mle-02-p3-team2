"""질문 한 건으로 품목분류·관세 GraphRAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_graph.main "HS 330499 를 베트남에 수출할 때 관세율은?"
  uv run python -m trade_compliance_assistant.simple_graph.main "질문" --search-only
  uv run python -m trade_compliance_assistant.simple_graph.main --sources    # 데이터 출처·이용 조건 (API·DB 호출 없음)
검색 전용에서도 질문 분석·임베딩·HS 후보 선택(관세율 질문)은 OpenAI API 로 실행합니다.
"""

import argparse                                                                                            # 질문과 검색 전용·자세한 로그 옵션 해석
import sys                                                                                                 # 터미널 출력 인코딩을 UTF-8로 설정

from common.query_log_config import configure_terminal_logging, load_project_environment          # 프로젝트 환경 로드와 공통 로그 포맷

from .service.trade_answer_service import readable_answer, source_label                                    # 근거 인용과 출처 ID를 읽기 쉬운 이름으로 표시
from .controller.trade_graph_controller import answer_trade_graph_question                                 # 화면과 공유하는 GraphRAG 요청 진입점
from .config import DATA_SOURCE_FOOTER, DATA_SOURCE_NOTICE                                                 # 데이터 출처·이용 조건 안내
from .model.trade_result_model import TradeResult                                                          # Controller 가 돌려주는 결과 자료형

APP_LOGGERS = ("trade_compliance_assistant",)


# ==============================================================
# 질문 결과를 상태·근거·그래프 탐색·Agent 순서와 해당 로그 요청 ID로 출력
# ==============================================================
def print_result(result: TradeResult) -> None:
    print(f"상태: {result['status']}")                                                                       # Controller가 분류한 요청 상태를 먼저 출력해 아래 결과의 의미를 구분

    if result.get("answer"):                                                                               # 답변 생성 결과가 있을 때만 근거 인용을 포함한 문장을 표시
        print("\n" + readable_answer(result["answer"], result["documents"]))                               # 내부 인용 ID를 출처명과 연결해 사람이 읽을 답변으로 출력

    if result.get("withheld_reason"):                                                                      # 정책·근거 검사로 답변을 보류한 경우 그 사유 코드 표시
        print(f"보류 분류: {result['withheld_reason']}")                                                       # 답변 내용과 별도로 분류값을 확인할 수 있게 출력

    for item in result["restrictions"]:                                                                    # 사용 정책으로 조회에서 제외된 원천 안내를 순서대로 출력
        print(f"지원하지 않는 자료: {item['message']}")                                                            # 정책 제한 메시지를 사용자에게 표시

    for problem in result["problems"]:                                                                     # 실행 중 확인된 추가 검증 문제를 각각 표시
        print(f"보류 사유: {problem}")                                                                         # 여러 문제가 있을 때 한 항목씩 출력

    print_rule_path(result)                                                                                # 규정 단계 경로·등급·갈림 질문(규정 단계를 쓴 실행만)

    if result["hs_candidates"]:                                                                            # 구성품 단위 HS 후보가 있을 때 후보 목록 섹션을 표시
        print("\n[구성품별 HS 후보 - 확정 아님]")                                                                    # 후보와 법적 확정 분류를 혼동하지 않도록 제목에 구분

        for item in result["hs_candidates"]:                                                               # 각 구성품에 대해 검색된 후보와 판단 근거를 순회
            grade = f" [근거 등급 {item['grade']}]" if item.get("grade") else ""                               # 규정 단계를 쓴 실행이면 등급 표시
            print(f"  {item['component']}: {item['hs6']} {item['name']} ({item['basis']}){grade}")         # 코드·품명·후보 근거를 한 줄로 표시
    tariffs = [doc for doc in result["documents"] if doc["kind"] == "tariff"]                              # 정형 관세율 문서는 SQL 조회 결과로 따로 분리

    if tariffs:                                                                                            # 정확한 Oracle SQL 조회 결과가 존재하는 경우에만 표시
        print("\n[관세율 - SQL 조회 결과]")                                                                       # RAG 문서 근거와 정형 관세율 조회를 구분하는 제목

        for doc in tariffs:                                                                                # 조회된 관세율 문서를 결과 순서대로 출력
            print(doc["text"])                                                                             # 국가·기간·품목 조건에 맞춘 원문 표시값 출력
    searched = [doc for doc in result["documents"] if doc["kind"] != "tariff"]                             # 검색하거나 관계 탐색 뒤 읽은 결정·규정 문서를 근거로 출력

    if searched:                                                                                           # 관세율 외에 검색으로 확보한 사례·규정 근거가 있을 때 표시
        print("\n[RAG 근거]")                                                                                # 검색 근거와 SQL 관세율 섹션을 나누는 제목

        for title, group in grouped(searched):                                                             # 같은 주의 여러 청크는 한 줄로 묶음
            doc = group[0]
            ids = ", ".join(item["id"] for item in group)
            print(f"  {source_label(doc)} [{ids}] {title} - {doc['locator']}")                             # 출처명·식별자·제목·인용 위치를 함께 출력

    if result["chunk_hits"]:                                                                               # 내부 검색에서 반환한 청크 진단 정보가 있을 때만 표시
        print("\n[검색 청크 - 상위 5개]")                                                                         # 사용자 답변 근거와 검색 후보 진단을 구분하는 제목

        for hit in [hit for hit in result["chunk_hits"] if hit["final_rank"] <= 5]:                        # 최종 결합 순위가 5위 이내인 후보만 표시 대상으로 선택
            similarity = "-" if hit["similarity"] is None else f"{hit['similarity']:.4f}"                  # 벡터 순위에 없던 청크는 유사도 대신 대시를 표시
            print(f"  {hit['group']} {hit['final_rank']}위 유사도 {similarity} (벡터 {hit['vector_rank']}, "
                  f"키워드 {hit['keyword_rank']}) {hit['unit_locator']}")                                     # 벡터·BM25 순위와 Oracle 원문 위치를 후보별로 출력

    if result["graph"]:                                                                                    # 그래프를 실제로 배정한 요청에서만 성공·실패·제한 상태를 표시
        print(f"\n[그래프 탐색] 상태 {result['graph']['status']} · 시작 연번 {result['graph']['start_entries']}")     # 그래프 상태와 탐색 출발점으로 실제 관계 탐색 여부를 요약

        for step in result["graph"]["traversals"]:                                                         # 탐색 종류별 경로 수와 시작점 부족 등 생략 사유를 표시
            print(f"  {step['label']}: {len(step['paths'])}건 {step.get('skipped', '')}")                   # 탐색 종류별 경로 수와 시작 조건으로 생략된 이유 출력

            for path in step["paths"][:5]:                                                                 # CLI는 종류별 상위 다섯 경로만 표시하고 원문 확보 여부를 구분
                print(f"    {path['text']}  [{path['evidence_id'] or '근거로 읽지 않음'}]")                       # 경로 관계와 Oracle 원문 근거 ID 연결 여부 출력

    for gap in result["gaps"]:                                                                             # 검색했지만 확인하지 못한 정보 항목을 각각 표시
        print(f"확인하지 못함: {gap}")                                                                           # 답변에서 다루지 못한 범위를 사용자에게 알림

    for notice in result["notices"]:                                                                       # 이용 조건·자료 해석에 관한 주의 문구를 순회
        print(f"※ {notice}")                                                                               # 본문 답변과 구분되는 안내 표시로 출력

    if result["agent_log"]:                                                                                # Supervisor가 기록한 실제 실행 단계가 있을 때 표시
        print("\n[처리 경로] " + " → ".join(entry["agent"] for entry in result["agent_log"]))                  # 각 Agent 이름을 화살표로 연결해 실행 순서를 요약
    print(f"REQUEST_ID: {result['request_id']}")                                                           # 같은 요청의 SQL·Cypher·JSONL 로그를 찾을 수 있게 식별자 출력


# ==============================================================
# 근거 문서를 제목별로 묶음: 규정은 같은 주 단위의 청크를 한 묶음으로, 나머지는 문서 하나씩 (순서 유지)
# ==============================================================
def grouped(documents: list) -> list[tuple[str, list]]:
    groups: dict[str, list] = {}                                                                           # {묶음 키: 문서 목록}

    for doc in documents:
        groups.setdefault(doc["title"] if doc["kind"] == "rule" else doc["id"], []).append(doc)
    return [(items[0]["title"], items) for items in groups.values()]


# ==============================================================
# 규정 단계 경로와 다시 물을 때 쓸 옵션을 출력
# ==============================================================
def print_rule_path(result: TradeResult) -> None:
    path = result.get("rule_path")                                                                         # 규정 단계를 안 쓴 실행이면 None

    if not path:
        return
    print(f"\n[분류 경로 - 관세율표 규정 단계] 근거 등급 {result.get('badge') or '보류'}")                                   # 제목과 답변 전체 배지

    for row in path["chapters"]:                                                                           # 류와 주 판단
        quote = f" / 주: {row['note_quote']}" if row["note_quote"] else ""
        print(f"  제{int(row['chapter'])}류 {row['name']} [{row['status']}] {row['reason']}{quote}")

    for row in path["headings"]:                                                                           # 고른 호
        print(f"  {row['heading']}호 {row['name']} ({row['component'] or '물품'}) {row['reason']}")

    for row in path["questions"]:                                                                          # 갈림 질문과 다시 묻는 방법
        print(f"  {row['id']} {row['question']}")
        print(f"     예 → --fact \"{row['yes_fact']}\"   아니요 → --fact \"{row['no_fact']}\"")
    print("  류가 틀리면 --reject-chapter 류2자리, 맞으면 --confirm-chapter 류2자리 를 붙여 같은 질문을 다시 실행하세요.")


# ==============================================================
# CLI 질문과 검색 전용·로그 출력 옵션을 해석해 GraphRAG Controller에 넘김
# ==============================================================
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")                                                               # 한글 결과가 터미널 인코딩에 깨지지 않도록 출력 인코딩 지정
    parser = argparse.ArgumentParser(description="품목분류·관세 GraphRAG")                                       # CLI 옵션 도움말과 단일 질문 진입점을 구성
    parser.add_argument("question", nargs="?", help="질문")                                                  # 출처만 볼 때는 질문을 생략할 수 있음
    parser.add_argument("--sources", action="store_true", help="데이터 출처·이용 조건·지원 범위 출력")                    # API·DB 호출 없이 안내만 출력
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")                      # 플래그가 있으면 답변 생성 단계를 생략하는 불리언 옵션
    parser.add_argument("--verbose", action="store_true", help="외부 라이브러리 포함 DEBUG 로그 출력")                  # 상세 단계 로그를 켜는 불리언 옵션
    parser.add_argument("--confirm-chapter", action="append", default=[], help="맞다고 고른 류 2자리(여러 번 가능)")    # 규정 단계 류 확정
    parser.add_argument("--reject-chapter", action="append", default=[], help="아니라고 고른 류 2자리(여러 번 가능)")    # 규정 단계 류 제외
    parser.add_argument("--fact", action="append", default=[], help="갈림 질문에 답한 사실 문장(여러 번 가능)")            # 사용자 답 사실
    args = parser.parse_args()                                                                             # 질문과 옵션을 실행할 인자 값으로 확정

    if args.sources:                                                                                       # 출처 확인 요청
        print(DATA_SOURCE_NOTICE.replace("**", "").strip())                                                # Markdown 강조 표시를 빼고 출력
        return                                                                                             # 질문 실행 없이 종료

    if not args.question:                                                                                  # 출처 확인이 아니면 질문이 필요
        parser.error("질문을 입력하세요")                                                                          # 사용법과 함께 종료

    load_project_environment()                                                                             # 저장소 루트와 사용자 환경에서 프로젝트 설정을 읽음
    configure_terminal_logging(APP_LOGGERS, default="DEBUG" if args.verbose else "INFO")                   # 옵션에 따라 출력 수준을 바꾸고 공통 로그 형식을 적용
    choices = {"confirmed_chapters": args.confirm_chapter, "rejected_chapters": args.reject_chapter, "facts": args.fact}  # 앞 결과를 보고 고른 답(없으면 빈 목록)
    print_result(answer_trade_graph_question(args.question, search_only=args.search_only, choices=choices))  # 입력 질문을 GraphRAG Controller에 전달하고 응답을 터미널에 표시
    print(f"\n{DATA_SOURCE_FOOTER}")                                                                       # 결과 뒤에 출처 표시


if __name__ == "__main__":                                                                                 # python -m으로 실행할 때만 질문 인자를 처리
    main()                                                                                                 # 모듈을 직접 실행한 경우 CLI 진입 함수를 호출
