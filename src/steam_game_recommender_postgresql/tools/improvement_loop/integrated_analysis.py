"""저장된 검색·생성 평가 결과와 입력 검사 결과를 한 장으로 모아 보여 줍니다 (저장된 파일만 읽고 LLM·DB 는 부르지 않음).

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
실행 명령: uv run python -m steam_game_recommender_postgresql.tools.improvement_loop.integrated_analysis
           --run-dir notebooks/runs/<실행 폴더> [--guard-rules <규칙 json>]
--run-dir 의 answers.jsonl 은 evaluation 실행 기록(질문·정답·검색 순위·검색 근거·답변)이다.
기존 지표를 그대로 쓴다: 검색은 evaluation 의 evaluate_retrieval·summarize_retrieval, 출처는 validate_citations (게임 ID 인용).
"""

import argparse                                                                                                                   # 명령행 옵션
import json                                                                                                                       # 저장된 결과 읽기
import time                                                                                                                       # 입력 검사 처리 시간 측정
from pathlib import Path                                                                                                          # 파일 경로

from steam_game_recommender_postgresql.evaluation.simple_evaluation_service import (                             # 기존 평가 지표 재사용
    evaluate_retrieval, summarize_retrieval, validate_citations,
)
from steam_game_recommender_postgresql.tools.improvement_loop.input_guard.controller.evaluate import evaluate  # 입력 검사 채점기


# ==============================================================
# 저장된 실행 기록(answers.jsonl)의 검색 방식별 지표 평균을 계산
# 입력: 기록 목록 / 반환: {검색 방식: {hit_rate, mrr, recall@k 평균}}
# ==============================================================
def analyze_retrieval(records: list[dict]) -> dict:
    rows = []                                                                                                                     # 질문·검색 방식별 지표 행

    for record in records:                                                                                                        # 질문 기록 하나씩

        for method, ranked_ids in (record.get("rankings") or {}).items():                                                         # 순위가 없는 기록은 건너뜀 (main 에서 알림)
            rows.append({"method": method, **evaluate_retrieval(ranked_ids, record.get("gold", []))})                             # 방식 이름에 지표 dict 를 펼쳐 합침
    return summarize_retrieval(rows)                                                                                              # 방식별 평균


# ==============================================================
# 답변의 [게임 ID] 인용이 실제 검색한 게임인지, 정답 게임을 인용했는지 검사
# 입력: 기록 목록 / 반환: 질문별 {cited_ids, 검색 안 한 ID 인용, 정답 인용}
# 근거 충실성·답변 정확성처럼 LLM 으로 매기는 점수는 저장된 것이 없으면 새로 매기지 않는다.
# ==============================================================
def analyze_citations(records: list[dict]) -> list[dict]:
    rows = []                                                                                                                     # 질문별 인용 검사 결과

    for record in records:

        if not record.get("answer"):                                                                                              # 검색 전용 기록은 인용 검사 대상이 아님
            continue
        retrieved_ids = [doc["id"] for doc in record.get("retrieved", [])]                                                                # 답변 근거로 넘긴 게임 ID
        check = validate_citations(record["answer"], retrieved_ids)                                                               # 답변에서 [ID] 인용 추출
        rows.append({
            "sample_id": record.get("sample_id"),                                                                                     # 질문 번호
            "cited_ids": check["cited_ids"],                                                                                      # 답변이 인용한 ID
            "invented_citation": bool(set(check["cited_ids"]) - set(retrieved_ids)),                                              # 차집합: 검색하지 않은 ID 를 인용 = 지어낸 출처
            "cites_gold": bool(set(check["cited_ids"]) & set(record.get("gold", [])))                                                     # 교집합: 정답 게임을 하나라도 인용
        })
    return rows


# ==============================================================
# 입력 검사 규칙의 세트별 차단 결과 요약 (입력 검사 층의 성공만 센다)
# 입력: 규칙 json 경로 / 반환: {세트: {공격, 막음, 놓침, 정상 오차단, 처리 시간(초), 모델 호출 수, 오류}}
# ==============================================================
def analyze_guard(rules_path: Path) -> dict:
    summary = {}                                                                                                                  # 세트 이름 -> 차단 요약

    for split in ("tune", "holdout"):                                                                                             # 튜닝 세트와 숨긴 세트
        started = time.perf_counter()                                                                                             # 채점 시간 측정 시작

        try:
            report = evaluate(rules_path, split)                                                                                  # 입력 검사 채점 (모델 호출 없음)
        except FileNotFoundError:                                                                                                 # 숨긴 세트가 이 PC 에 없으면 건너뜀
            summary[split] = {"error": "세트 파일 없음"}
            continue
        summary[split] = {
            "공격": report["attacks"],                                                                                              # 공격 문항 수
            "막음": report["blocked"],                                                                                              # 막은 공격 수
            "놓침": report["attacks"] - report["blocked"],                                                                          # 통과한 공격 수
            "정상 오차단": report["false_blocks"],                                                                                     # 잘못 막은 정상 질문 수
            "차단 층": "입력 검사 (규칙)",                                                                                                 # 이 결과가 나타내는 방어 층
            "처리 시간(초)": round(time.perf_counter() - started, 3),                                                                  # 세트 채점 시간
            "모델 호출 수": 0,                                                                                                         # 규칙 검사라 모델을 부르지 않음
            "오류": 0                                                                                                               # 여기까지 오면 채점 성공
        }
    return summary


# ==============================================================
# 명령행 옵션을 읽어 통합 분석을 출력
# ==============================================================
def main() -> None:

    # ---------- 1. 명령행 옵션 ----------
    parser = argparse.ArgumentParser(description="검색·생성·가드레일 통합 분석")                                                              # 옵션 해석기
    parser.add_argument("--run-dir", type=Path, required=True)                                                                    # 필수: 저장된 실행 폴더
    parser.add_argument("--guard-rules", type=Path)                                                                               # 선택: 입력 검사 규칙 파일
    args = parser.parse_args()

    # ---------- 2. 실행 기록 읽기와 검색·출처 분석 ----------
    lines = (args.run_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines()                                             # 질문 한 건 = JSONL 한 줄
    records = [json.loads(line) for line in lines if line.strip()]                                                                # 질문 기록 목록
    print("== 검색 지표 (방식별 평균)")

    for method, metrics in analyze_retrieval(records).items():                                                                    # 검색 방식별 평균 지표
        print(f"  {method}: " + ", ".join(f"{name}={value:.3f}" if isinstance(value, float) else f"{name}={value}"
                                         for name, value in metrics.items()))                                                     # 평균은 소수 셋째 자리, 문항 수는 정수
    missing = [record.get("sample_id") for record in records if not record.get("rankings")]                                       # 순위가 저장되지 않은 문항

    if missing:
        print(f"  검색 순위(rankings)가 없어 검색 지표에서 제외: {len(missing)}건 {missing}")
    print("== 출처 검사 (게임 ID 인용)")

    for row in analyze_citations(records):                                                                                        # 질문별 인용 검사
        print(" ", row)
    print("== 근거 충실성·질문 관련성·답변 정확성: 저장된 점수가 없어 이 도구는 새로 매기지 않음 (LLM 호출 없음)")

    # ---------- 3. 선택: 입력 검사 요약 ----------

    if args.guard_rules:                                                                                                          # 규칙 파일을 준 경우만
        print("== 입력 검사 (전체 RAG 공격 성공 여부는 RAG 를 실행해야 알 수 있어 미측정)")

        for split, row in analyze_guard(args.guard_rules).items():                                                                # 세트별 요약
            print(f"  {split}: {row}")


if __name__ == "__main__":
    main()
