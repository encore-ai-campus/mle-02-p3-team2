"""질문 한 건으로 품목분류·관세 Multi-Agent RAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_project.main "질문"
  uv run python -m trade_compliance_assistant.simple_project.main "질문" --search-only
검색 전용에서도 안전성 검사·질문 분석·임베딩은 OpenAI API 로 실행합니다.
"""

import argparse                                                                                     # 위치 인자 질문과 선택 플래그를 파싱
import logging                                                                                      # 터미널 로그 수준과 형식 설정

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment                      # 공통 환경 설정 로딩과 요청 로그 형식

from .controller.trade_controller import answer_trade_question                                      # CLI와 Streamlit이 공유하는 단일 질문 진입점


# ==============================================================
# CLI 인자를 읽어 단일 질문을 실행하고 응답 및 근거를 터미널에 표시
# --search-only는 답변·검증 단계를 건너뛰는 요청 옵션이다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="품목분류·관세 Multi-Agent RAG")                         # CLI 질문 위치 인자와 실행 모드를 등록할 파서 생성
    parser.add_argument("question", help="질문")                                                      # 실행 시 반드시 입력할 단일 질문을 위치 인자로 등록
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")               # 플래그가 있으면 답변 생성 단계를 생략하는 불리언 옵션
    args = parser.parse_args()                                                                      # 질문 문자열과 검색 전용 플래그를 속성으로 받음
    load_project_environment()                                                                      # 저장소 루트와 사용자 환경에서 프로젝트 설정을 읽음
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)                                # 요청·Agent 로그를 공통 형식으로 터미널에 출력
    result = answer_trade_question(args.question, search_only=args.search_only)                     # CLI가 Oracle이나 Agent를 직접 호출하지 않고 Controller에 위임
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")                         # 끝 상태와 실제 방문한 Node 순서를 출력

    for doc in result["documents"]:                                                                 # 근거 ID와 제목을 출력해 사용자 답변의 인용을 확인
        print(f"  [{doc['id']}] {doc['title']} - {doc['source']['title']}")                         # 답변에 제공된 근거 ID·제목·공식 원천 표시

    for item in result["restrictions"]:                                                             # 정책이 사용을 막은 항목마다 사유를 표시
        print(f"사용 제한: {item['message']}")                                                          # 데이터 사용 정책으로 공개하지 않은 자료의 이유 출력

    for gap in result["gaps"]:                                                                      # 검색과 정형 조회가 확인하지 못한 항목을 한 줄씩 표시
        print(f"확인하지 못함: {gap}")                                                                    # 답변에서 다루지 못한 범위를 사용자에게 알림

    if result.get("answer"):                                                                        # 검색 전용이면 없을 수 있는 답변을 존재할 때만 출력
        print("\n" + result["answer"])                                                              # 검색 근거를 바탕으로 생성된 최종 답변을 터미널에 출력

    for notice in result["notices"]:                                                                # 자료 이용 조건과 기준 판본 안내 표시
        print(f"※ {notice}")                                                                        # 본문 답변과 구분되는 안내 표시로 출력


if __name__ == "__main__":                                                                          # python -m으로 시작할 때만 인자 파싱 실행
    main()                                                                                          # 모듈을 직접 실행한 경우 CLI 진입 함수를 호출
