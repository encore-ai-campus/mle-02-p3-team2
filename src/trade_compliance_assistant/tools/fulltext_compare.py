"""전문 검색 시험 인덱스(Oracle Text, Neo4j Full-text)와 기존 Kiwi+BM25 기준값의 키워드 검색 품질을 비교합니다. (읽기 전용, 유료 API 없음)

이 도구는 시험 인덱스가 만들어진 뒤에 쓴다. 인덱스를 만들거나 지우지 않고 조회만 한다.
기준 비교 계획(문항·기대값·기준일)은 baseline_measure.py 가 고정한 공개 측정 결과 JSON 을 그대로 읽는다.

  uv run python -m trade_compliance_assistant.tools.fulltext_compare run    --run-id RUN --baseline-json <기준값 JSON> --variant kiwi_full                             # 기준 Kiwi+BM25 재계산(기준값 JSON 과 같아야 한다)
  ... run    --run-id RUN --baseline-json <기준값 JSON> --variant kiwi_body_only
  ... run    --run-id RUN --baseline-json <기준값 JSON> --variant oracle_kiwi_tokens     # Oracle Text, 질의어는 Kiwi 키워드 (인덱스 필요)
  ... run    --run-id RUN --baseline-json <기준값 JSON> --variant oracle_raw_words       # Oracle Text, 질의어는 질문 어절
  ... run    --run-id RUN --baseline-json <기준값 JSON> --variant neo4j_cjk_raw          # Neo4j cjk, 질문 원문
  ... run    --run-id RUN --baseline-json <기준값 JSON> --variant neo4j_cjk_kiwi_tokens  # Neo4j cjk, Kiwi 키워드
  ... report --run-id RUN --baseline-json <기준값 JSON> --output <공개 JSON 경로>

비교 대상 범위(변형마다 다른 점은 문서에 기록): 청크는 본문(CHUNK_BODY)만, HS 품명은 한글명·영문명만 색인한다.
기준 Kiwi+BM25 는 규정 위치+본문, 상위 호 품명+한글명+영문명을 쓰므로 kiwi_body_only 변형으로 코퍼스 차이와 분석기 차이를 분리한다.
허용 원천·문서 종류 필터는 기준 코퍼스(Corpus.by_id)와의 교집합으로 같게 적용한다(DB 안 필터 통합은 구현 단계에서 한다).
"""

import argparse                                                                                                                                        # 하위 명령과 변형 선택
import json                                                                                                                                            # 기준값·결과 JSON 입출력
import re                                                                                                                                              # 질의어 정리와 이스케이프
import statistics                                                                                                                                      # 시간 중앙값
import sys                                                                                                                                             # 경로 설정
import time                                                                                                                                            # 조회 시간 측정
from pathlib import Path                                                                                                                               # 경로 처리

from trade_compliance_assistant.tools.baseline_measure import (                                                                     # 기준 측정 도구의 공용 함수 재사용
    AS_OF, KINDS, PROJECT_ROOT, load_package, prepare, run_dir, sha256_of)

VARIANTS = ("kiwi_full", "kiwi_body_only", "oracle_kiwi_tokens", "oracle_raw_words", "neo4j_cjk_raw", "neo4j_cjk_kiwi_tokens")                         # 비교 변형
ORACLE_CHUNK_INDEX_HINT = "IDX_TCA_DOC_SEM_CHUNK_BODY_TXT"                                                                                             # 시험 인덱스 이름(문서의 DDL 과 같음)
NEO4J_CHUNK_INDEX = "TCA_CHUNK_TEXT_CJK"                                                                                                               # Neo4j 청크 본문 Full-text 인덱스 이름
NEO4J_HS_INDEX = "TCA_HS_CODE_NAME_CJK"                                                                                                                # Neo4j HS 품명 Full-text 인덱스 이름
RAW_FETCH = 300                                                                                                                                        # 인덱스에서 먼저 가져오는 후보 수(필터 뒤 상위 20 사용)
LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')                                                                                            # Lucene 예약 문자


# ==============================================================
# 질의 문자열 만들기
# ==============================================================
def oracle_query(words: list[str]) -> str:
    cleaned = [re.sub(r"[{}\\]", "", word).strip() for word in words]                                                                                  # 이스케이프 기호 제거
    unique = list(dict.fromkeys(word for word in cleaned if word))                                                                                     # 순서를 지키며 중복 제거
    return " ACCUM ".join("{" + word + "}" for word in unique)                                                                                         # 단어별 합산 점수(ACCUM)로 결합


def raw_words(question: str) -> list[str]:
    return [word for word in re.split(r"[\s,.;:?!()\[\]\"'·ㆍ~/]+", question) if len(word) > 1]                                                         # 질문을 어절로 나눔(형태소 분석 없음)


def lucene_query(text: str) -> str:
    return LUCENE_SPECIAL.sub(r"\\\1", text)                                                                                                           # 예약 문자를 이스케이프해 검색어로만 취급


# ==============================================================
# 변형별 인덱스 조회. 청크 ID 와 점수를 점수 내림차순으로 반환한다(읽기 전용)
# ==============================================================
def oracle_rows(repository: object, sql: str, parameters: dict) -> list[tuple]:
    sys.path.insert(0, str(PROJECT_ROOT / "database" / "oracle" / "tools"))                                                                            # 공통 접속 헬퍼 경로
    from oracle_connect import connect_app                                                                                                             # 읽기용 접속 함수
    connection = connect_app()                                                                                                                         # 읽기 전용으로만 사용
    try:
        cursor = connection.cursor()                                                                                                                   # 커서
        cursor.execute("SET TRANSACTION READ ONLY")                                                                                                    # 읽기 전용 트랜잭션
        cursor.execute(sql, parameters)                                                                                                                # CONTAINS 조회
        return cursor.fetchall()                                                                                                                       # (키, 점수) 행
    finally:
        connection.close()                                                                                                                             # 접속 종료


CHUNK_SQL = ("SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID, SCORE(1) AS TXT_SCORE "
             "FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C WHERE CONTAINS(C.CHUNK_BODY, :Q, 1) > 0 "
             "ORDER BY TXT_SCORE DESC, CHUNK_ID FETCH FIRST :N ROWS ONLY")                                                                             # 청크 본문 Oracle Text 조회
HS_SQL = ("SELECT H.HS_CD, SCORE(1) AS TXT_SCORE FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H "
          "WHERE CONTAINS(H.NM_KO, :Q, 1) > 0 AND LENGTH(H.HS_CD) = 6 ORDER BY TXT_SCORE DESC, H.HS_CD FETCH FIRST :N ROWS ONLY")                      # HS6 품명 Oracle Text 조회
NEO4J_CHUNK_CY = ("CALL db.index.fulltext.queryNodes($index, $q, {limit: $n}) YIELD node, score "
                  "RETURN node.chunk_id AS id, score ORDER BY score DESC, id")                                                                         # 청크 본문 Full-text 조회
NEO4J_HS_CY = ("CALL db.index.fulltext.queryNodes($index, $q, {limit: $n}) YIELD node, score "
               "WHERE size(node.hs_code) = 6 RETURN node.hs_code AS id, score ORDER BY score DESC, id")                                                # HS6 품명 Full-text 조회


def neo4j_rows(repository: object, cypher: str, parameters: dict) -> list[tuple]:
    session = repository.session                                                                                                                       # Neo4j 래퍼
    with session.driver.session(database=session.database, default_access_mode="READ") as neo:                                                         # 읽기 모드 세션
        return neo.execute_read(lambda tx: [(row["id"], row["score"]) for row in tx.run(cypher, **parameters)])                                        # (키, 점수) 행


# ==============================================================
# 문항 하나의 기대값 대비 지표: 기대 연번의 결정 순위, 상위 20 청크 포함, 결과 수, 기대 없는 상위 5, HS 후보 포함
# ==============================================================
def metrics_of(item: dict, corpus: object, entry: dict) -> dict:
    chunk_ids = [cid for cid, _ in entry["kinds"][KINDS[0]]]                                                                                           # 결정 사례 상위 20 청크
    decisions: list[str] = []                                                                                                                          # 순위 순 결정 ID(중복 제거)
    for chunk_id in chunk_ids:                                                                                                                         # 청크가 속한 결정으로 환산
        decision_id = corpus.by_id[chunk_id].get("classification_decision_id")                                                                         # 결정 사례 청크의 결정 ID
        if decision_id and decision_id not in decisions:                                                                                               # 같은 결정은 한 번만
            decisions.append(decision_id)
    expected = [f"20261211_{number:06d}" for number in item["expected_entries"]]                                                                       # 기대 결정 ID(연번 6자리)
    ranks = [decisions.index(decision) + 1 if decision in decisions else None for decision in expected]                                                # 기대 결정의 순위(없으면 None)
    return {"result_count": len(chunk_ids), "decisions": decisions[:5], "expected_rank": ranks,
            "expected_in_top5": [rank is not None and rank <= 5 for rank in ranks], "expected_in_top20_chunks": [rank is not None for rank in ranks],
            "top5_without_expected": bool(expected) and not any(decision in expected for decision in decisions[:5]),
            "hs_hit": [code in entry["hs"] for code in item["expected_codes"]]}                                                                        # 지표 모음


# ==============================================================
# run: 한 변형으로 44문항의 청크·HS 순위를 구한다. 문항마다 조회 시간을 기록한다
# ==============================================================
def command_run(args: argparse.Namespace) -> None:
    base = json.loads(Path(args.baseline_json).read_text(encoding="utf-8"))                                                                            # 고정한 기준값(문항·기대값)
    out = run_dir(f"fulltext_{args.run_id}")                                                                                                           # 원시 결과 폴더(Git 제외)
    target = out / f"{args.variant}.json"                                                                                                              # 변형 결과 파일
    if target.exists():                                                                                                                                # 기존 결과는 덮어쓰지 않는다
        raise SystemExit(f"이미 있는 결과 파일입니다: {target}")
    ctx = load_package("simple_project_graph" if args.variant.startswith("neo4j") else "simple_project")                                               # 기준 코퍼스와 접속 준비
    prepare(ctx)                                                                                                                                       # 정책·청크·품명·코퍼스 준비
    corpus = ctx["corpus"]                                                                                                                             # 기준 Kiwi 코퍼스(허용 청크·품명 집합)
    corpus_all = corpus                                                                                                                                # 청크 -> 결정 매핑과 필터는 항상 기준 코퍼스를 쓴다
    results: dict = {"variant": args.variant, "as_of": AS_OF, "questions": {}}                                                                         # 결과 모음

    if args.variant == "kiwi_body_only":                                                                                                               # 코퍼스 차이를 분리하는 변형
        body_chunks = [dict(chunk, unit_locator=None) for chunk in corpus.chunks]                                                                      # 규정 위치를 뺀 청크
        body_headings = [dict(row, heading_name_ko=None) for row in corpus.headings]                                                                   # 상위 호 품명을 뺀 품명
        corpus = ctx["search"].Corpus(body_chunks, body_headings)                                                                                      # 본문·품명만의 Kiwi+BM25 코퍼스

    for item in base["questions"]:                                                                                                                     # 고정된 44문항
        entry: dict = {"ms": {}, "kinds": {}}                                                                                                          # 문항 결과
        question = item["question"]                                                                                                                    # 질문 원문
        words = corpus.keywords(question)                                                                                                              # Kiwi 질의어
        for kind in KINDS:                                                                                                                             # 결정 사례, 해석 규정
            started = time.perf_counter()                                                                                                              # 조회 시작
            if args.variant.startswith("kiwi"):                                                                                                        # 메모리 BM25
                ids = corpus.search_chunks(question, kind, 20)                                                                                         # 상위 20 청크
                scored = [[cid, None] for cid in ids]                                                                                                  # 점수는 기준 도구와 달라 기록하지 않음
            else:
                scored = fulltext_chunks(ctx, args.variant, question, words, kind, corpus)                                                             # 인덱스 조회 후 필터
            entry["ms"][kind] = round((time.perf_counter() - started) * 1000, 2)                                                                       # 조회 시간
            entry["kinds"][kind] = scored                                                                                                              # (청크, 점수)
        started = time.perf_counter()                                                                                                                  # 품명 조회 시작
        if args.variant.startswith("kiwi"):
            entry["hs"] = corpus.search_headings(question, 8)                                                                                          # 품명 BM25 상위 8
        else:
            entry["hs"] = fulltext_headings(ctx, args.variant, question, words, corpus)                                                                # 인덱스 조회 후 필터
        entry["ms"]["HS"] = round((time.perf_counter() - started) * 1000, 2)                                                                           # 품명 조회 시간
        results["questions"][item["id"]] = entry                                                                                                       # 문항 결과 저장
        entry["metrics"] = metrics_of(item, corpus_all, entry)                                                                                         # 기대값 대비 지표

    ctx["repo"].close()                                                                                                                                # 접속 종료
    target.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")                                                                       # 변형 결과 저장
    print(f"saved {target}")


def fulltext_chunks(ctx: dict, variant: str, question: str, words: list[str], kind: str, corpus: object) -> list[list]:
    if variant.startswith("oracle"):                                                                                                                   # Oracle Text
        text = oracle_query(words if variant == "oracle_kiwi_tokens" else raw_words(question))                                                         # 변형별 질의어
        rows = oracle_rows(ctx["repo"], CHUNK_SQL, {"Q": text, "N": RAW_FETCH}) if text else []                                                        # CONTAINS 조회
    else:                                                                                                                                              # Neo4j Full-text
        text = lucene_query(question if variant == "neo4j_cjk_raw" else " ".join(words))                                                               # 변형별 질의어
        rows = neo4j_rows(ctx["repo"], NEO4J_CHUNK_CY, {"index": NEO4J_CHUNK_INDEX, "q": text, "n": RAW_FETCH}) if text.strip() else []                # 조회
    allowed = [[cid, float(score)] for cid, score in rows if cid in corpus.by_id and corpus.by_id[cid]["document_kind"] == kind]                       # 기준 코퍼스와의 교집합
    return allowed[:20]                                                                                                                                # 상위 20


def fulltext_headings(ctx: dict, variant: str, question: str, words: list[str], corpus: object) -> list[str]:
    if variant.startswith("oracle"):                                                                                                                   # Oracle Text
        text = oracle_query(words if variant == "oracle_kiwi_tokens" else raw_words(question))                                                         # 변형별 질의어
        rows = oracle_rows(ctx["repo"], HS_SQL, {"Q": text, "N": RAW_FETCH}) if text else []                                                           # 조회
    else:                                                                                                                                              # Neo4j Full-text
        text = lucene_query(question if variant == "neo4j_cjk_raw" else " ".join(words))                                                               # 변형별 질의어
        rows = neo4j_rows(ctx["repo"], NEO4J_HS_CY, {"index": NEO4J_HS_INDEX, "q": text, "n": RAW_FETCH}) if text.strip() else []                      # 조회
    codes = list(dict.fromkeys(code for code, _ in rows if code in corpus.heading_by_code))                                                            # 기준 기준일 판본의 코드만, 중복 제거
    return codes[:8]                                                                                                                                   # 기준과 같은 상위 8


# ==============================================================
# report: 변형 결과를 같은 지표로 모은다
# 지표: 기대 결정 상위 5 포함, 상위 20 청크 포함, 결과 없음, 기대 없는 상위 5, HS 후보 포함, 기준(kiwi_full) 대비 상위 20 겹침, 시간 중앙값
# ==============================================================
def command_report(args: argparse.Namespace) -> None:
    base_path = Path(args.baseline_json)                                                                                                               # 고정한 기준값 JSON
    out = run_dir(f"fulltext_{args.run_id}")                                                                                                           # 변형 결과 폴더
    loaded = {name: json.loads((out / f"{name}.json").read_text(encoding="utf-8"))["questions"] for name in VARIANTS if (out / f"{name}.json").exists()}  # 있는 변형만
    if "kiwi_full" not in loaded:                                                                                                                      # 겹침 비교의 기준이 필요하다
        raise SystemExit("kiwi_full 변형을 먼저 실행하세요")
    summary: dict = {"baseline_file": base_path.name, "baseline_sha256": sha256_of(base_path), "variants": {}}                                         # 비교 요약

    for name, questions in loaded.items():                                                                                                             # 변형마다
        exp5 = exp20 = exp_total = empty = no_expected = hs_hit = hs_total = 0                                                                         # 합계 초기화
        overlaps: list[float] = []                                                                                                                     # 기준 대비 상위 20 겹침 비율
        for qid, entry in questions.items():                                                                                                           # 문항마다
            m = entry["metrics"]                                                                                                                       # 문항 지표
            exp_total += len(m["expected_in_top5"])                                                                                                    # 기대 연번 수
            exp5 += sum(m["expected_in_top5"])                                                                                                         # 상위 5 결정 포함 수
            exp20 += sum(m["expected_in_top20_chunks"])                                                                                                # 상위 20 청크 포함 수
            empty += m["result_count"] == 0                                                                                                            # 결과 없음 문항
            no_expected += m["top5_without_expected"]                                                                                                  # 기대 없는 상위 5 문항
            hs_hit += sum(m["hs_hit"])                                                                                                                 # HS 후보 포함 수
            hs_total += len(m["hs_hit"])                                                                                                               # 기대 HS 수
            reference = {cid for cid, _ in loaded["kiwi_full"][qid]["kinds"][KINDS[0]]}                                                                # 기준 상위 20 청크
            mine = {cid for cid, _ in entry["kinds"][KINDS[0]]}                                                                                        # 변형 상위 20 청크
            overlaps.append(len(reference & mine) / len(reference) if reference else 1.0)                                                              # 겹침 비율
        times = [entry["ms"][KINDS[0]] for entry in questions.values()]                                                                                # 조회 시간(ms)
        summary["variants"][name] = {"questions": len(questions), "expected_total": exp_total, "expected_in_top5_decisions": exp5,
                                     "expected_in_top20_chunks": exp20, "no_result_questions": empty, "top5_without_expected_questions": no_expected,
                                     "hs_hit": hs_hit, "hs_total": hs_total, "overlap_with_kiwi_full_mean": round(statistics.mean(overlaps), 3),
                                     "query_ms_median": round(statistics.median(times), 2), "per_question": {qid: e["metrics"] | {"ms": e["ms"]} for qid, e in questions.items()}}  # 요약
    out_path = Path(args.output)                                                                                                                       # 공개 JSON 경로
    if out_path.exists():                                                                                                                              # 기존 결과는 덮어쓰지 않는다
        raise SystemExit(f"이미 있는 결과 파일입니다: {out_path}")
    out_path.write_text(json.dumps(summary, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")                                              # 공개 요약 저장
    for name, data in summary["variants"].items():                                                                                                     # 화면 요약
        print(name, {k: v for k, v in data.items() if k != "per_question"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)                                        # 하위 명령 파서
    sub = parser.add_subparsers(dest="command", required=True)                                                                                         # run·report
    run_parser = sub.add_parser("run")                                                                                                                 # 변형 실행
    run_parser.add_argument("--run-id", required=True)                                                                                                 # 실행 식별자
    run_parser.add_argument("--baseline-json", required=True)                                                                                          # 고정한 기준값 JSON
    run_parser.add_argument("--variant", required=True, choices=VARIANTS)                                                                              # 비교 변형
    report_parser = sub.add_parser("report")                                                                                                           # 비교 요약
    report_parser.add_argument("--run-id", required=True)                                                                                              # 실행 식별자
    report_parser.add_argument("--baseline-json", required=True)                                                                                       # 고정한 기준값 JSON
    report_parser.add_argument("--output", required=True)                                                                                              # 공개 JSON 경로
    args = parser.parse_args()                                                                                                                         # 인자 해석
    {"run": command_run, "report": command_report}[args.command](args)                                                                                 # 선택한 명령 실행


if __name__ == "__main__":
    main()
