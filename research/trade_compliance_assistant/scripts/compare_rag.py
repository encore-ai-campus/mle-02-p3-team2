"""Vector RAG / 필터 Vector RAG / GraphRAG 비교.

실행: questions (정답을 CSV 에서 계산해 고정) -> estimate (비용 예상) -> run
세 방식은 같은 문서, 같은 LLM, 같은 답변 지시를 쓰고 검색 방법만 다르다.
임베딩은 data/cache 에 캐싱하고, 모든 API 호출의 토큰·비용을 tests/api_usage.csv 에 누적한다.
"""

import hashlib
import json
import re
import sys
import time
from datetime import datetime

import numpy as np
import pandas as pd
import tiktoken
from dotenv import find_dotenv, load_dotenv
from openai import OpenAI

from build_graph import load_graph
from poc_config import AGREEMENTS, PROCESSED, ROOT, TESTS, read_csv, write_csv

CHAT_MODEL = "gpt-4o-mini"
EMBED_MODEL = "text-embedding-3-small"
PRICE = {CHAT_MODEL: (0.15, 0.60), EMBED_MODEL: (0.02, 0.0)}      # USD / 1M tokens (입력, 출력) - 실행 전 확인 필요
BUDGET_USD = 3.0
VECTOR_TOP_K = 20
CONTEXT_TOKEN_LIMIT = 12000                                       # 세 방식 공통 컨텍스트 상한
ENCODER = tiktoken.get_encoding("o200k_base")
CACHE = ROOT / "data" / "cache"
USAGE = TESTS / "api_usage.csv"
IMPORTERS = {"USA": "미국", "EU": "EU(유럽연합)", "CHN": "중국", "VNM": "베트남", "JPN": "일본", "IND": "인도"}


def tokens(text: str) -> int:
    return len(ENCODER.encode(text))


def table(name: str) -> pd.DataFrame:
    return read_csv(PROCESSED / f"{name}.csv")


# ==============================================================
# 공통 문서 (노드 ID 를 문서 ID 로 사용)
# ==============================================================
def build_documents() -> dict:
    docs = {}
    hs = table("hs_codes").set_index("hs_code")
    names = {a: v[0] for a, v in AGREEMENTS.items()}

    def label(code):
        return f"HS {code} {hs.name_ko.get(code, '')} ({hs.name_en.get(code, '')})"

    def add(doc_id, text, **meta):
        docs[doc_id] = {"text": f"[{doc_id}] {text}", **meta}

    for code in table("target_hs6").hs6:
        add(f"HS:{code}", f"{label(code)}. 상위 4단위 {code[:4]}: {hs.name_ko.get(code[:4], '')}", kind="hs", hs6=code)
    for r in table("origin_rules").itertuples():
        warning = ("" if r.version_link_status != "changed_not_linked" else
                   f" 주의: 이 협정의 PSR 은 {r.psr_hs_version} 기준이며 현행 HS2022 {r.hs6} 와 1:1 대응이 아니다"
                   f"(연계표: {r.correlation_detail}). 현행 코드에 적용된다고 확정할 수 없다.")
        add(f"OR:{r.rule_id}", f"{label(r.hs6)} 의 {names[r.agreement_id]}({r.agreement_id}) 원산지결정기준"
            f"({r.psr_hs_version}, 품목구분 {r.division} {r.item_name_ko}): {' '.join(r.rule_text_ko.split())}{warning}",
            kind="rule", hs6=r.hs6, agreement=r.agreement_id, linked=r.version_link_status != "changed_not_linked")
    tariffs = table("tariff_rates")
    for (hs6, importer, key), group in tariffs.assign(k=tariffs.agreement_id.where(tariffs.agreement_id != "", tariffs.rate_type)).groupby(["hs6", "importer", "k"]):
        agreement = key if key in names else ""
        kind_name = f"{names[agreement]}({agreement}) 협정세율(한국산)" if agreement else f"{key} 세율(비특혜)"
        by_rate: dict = {}
        for r in group.itertuples():
            by_rate.setdefault(" ".join(r.rate_raw.split()), []).append(r.national_code)
        lines = "; ".join(f"{rate} [세번 {', '.join(codes[:6])}{' 외' if len(codes) > 6 else ''}]"
                          for rate, codes in by_rate.items())
        add(f"TG:{hs6}_{importer}_{key}", f"{label(hs6)} 의 {IMPORTERS[importer]} 수입 {kind_name}, "
            f"{group.tariff_year.iloc[0]}년 관세율표: {lines}", kind="tariff", hs6=hs6, importer=importer,
            agreement=agreement)
    refs = table("legal_references")
    for r in table("classification_cases").itertuples():
        mine = refs[refs.case_id == r.case_id]
        add(f"CASE:{r.case_id}", f"품목분류사례 {r.reference_no} ({r.decision_date}) 결정 HS {r.hs_code}. "
            f"품명: {r.item_name}. 물품설명: {r.description[:300]} 결정사유(발췌): {r.reason[-600:]} "
            f"명시된 근거: {', '.join(f'{x.ref_id}({x.label})' for x in mine.itertuples())}",
            kind="case", hs6=r.hs6)
    return docs


# ==============================================================
# 질문과 정답 (실행 전에 CSV 로부터 계산해 고정)
# ==============================================================
def make_questions() -> None:
    rules, tariffs, cases, refs = (table(n) for n in
                                   ("origin_rules", "tariff_rates", "classification_cases", "legal_references"))
    linked = rules[rules.version_link_status != "changed_not_linked"]

    def rule_ids(hs6, agreements=None):
        frame = linked[(linked.hs6 == hs6) & (linked.agreement_id.isin(agreements or list(AGREEMENTS)))]
        return [f"OR:{x}" for x in frame.rule_id]

    def fta_docs(hs6, importers):
        frame = tariffs[(tariffs.hs6 == hs6) & tariffs.importer.isin(importers) & (tariffs.agreement_id != "")]
        return sorted({f"TG:{hs6}_{r.importer}_{r.agreement_id}" for r in frame.itertuples()})

    def tagged(hs6, include, exclude=()):
        result = []
        for agreement, group in linked[linked.hs6 == hs6].groupby("agreement_id"):
            tags = set(";".join(group.rule_tags_derived).split(";"))
            if include in tags and not tags & set(exclude):
                result.append(agreement)
        return result

    def case_ids(hs6):
        return [f"CASE:{x}" for x in cases[cases.hs6 == hs6].case_id]

    def common_refs(hs6):
        mine = cases[cases.hs6 == hs6]
        counts = refs[refs.case_id.isin(mine.case_id)].groupby("ref_id").case_id.nunique()
        return sorted(counts[counts == len(mine)].index)

    note = refs[refs.ref_id == "NOTE-SEC16-2"].merge(cases[["case_id", "hs6"]], on="case_id")
    q = []

    def add(qid, kind, question, answer_format, expected, evidence):
        q.append({"qid": qid, "type": kind, "question": question, "answer_format": answer_format,
                  "expected": json.dumps(sorted(expected), ensure_ascii=False),
                  "gold_evidence": json.dumps(sorted(evidence))})

    ids = "협정 ID(KORUS,KOREU,KORCN,KORVN,KORAS,KORIN,RCEP) 목록"
    add("Q01", "단순", "HS 330499 물품에 한-미 FTA가 요구하는 세번변경기준은 무엇인가?",
        "CC, CTH, CTSH 중 해당하는 값 목록", ["CTH"], rule_ids("330499", ["KORUS"]))
    add("Q02", "단순", "HS 330499 한국산 물품을 EU에 수출할 때 협정관세율은?", "숫자(%) 문자열 목록", ["0"],
        fta_docs("330499", ["EU"]))
    add("Q03", "단순", "HS 850760 한국산 물품을 중국에 수출할 때 한-중 FTA 협정세율은?", "숫자(%) 문자열 목록",
        ["9.6"], ["TG:850760_CHN_KORCN"])
    add("Q04", "2-hop A", "HS 330499에 원산지결정기준이 확인되는 FTA 협정은 모두 무엇이며 기준은 각각 어떻게 다른가?", ids,
        sorted(linked[linked.hs6 == "330499"].agreement_id.unique()), rule_ids("330499"))
    add("Q05", "복수조건", "HS 330499에서 부가가치(RVC) 조건이나 선택 없이 세번변경기준만으로 원산지를 정하는 협정은?", ids,
        tagged("330499", "CTH", ("RVC",)), rule_ids("330499"))
    add("Q06", "2-hop A", "HS 190230에 2단위(류) 세번변경기준(CC)을 적용하는 협정은?", ids,
        tagged("190230", "CC"), rule_ids("190230"))
    add("Q07", "2-hop C", "HS 330499 한국산 물품의 협정세율이 0%(무세)로 확인되는 수입국은? (한 협정이라도 0%면 포함)",
        "국가코드(USA,EU,CHN,VNM,JPN,IND) 목록",
        sorted(tariffs[(tariffs.hs6 == "330499") & (tariffs.agreement_id != "") & (tariffs.rate_pct_derived == "0")].importer.unique()),
        fta_docs("330499", list(IMPORTERS)))
    add("Q08", "복수협정", "HS 330499 한국산 물품을 베트남에 수출할 때 협정별 세율 중 0%인 협정은?", ids,
        sorted(tariffs[(tariffs.hs6 == "330499") & (tariffs.importer == "VNM") & (tariffs.agreement_id != "")
                       & (tariffs.rate_pct_derived == "0")].agreement_id.unique()), fta_docs("330499", ["VNM"]))
    add("Q09", "2-hop B", "HS 330499로 결정한 품목분류사례들이 모두 공통으로 참조한 통칙(GIR)은?",
        "GIR-숫자 목록", [r for r in common_refs("330499") if r.startswith("GIR")], case_ids("330499"))
    add("Q10", "2-hop B", "HS 950300 품목분류사례 전부에 공통으로 명시된 법적 근거 ID는?",
        "근거 ID(GIR-n, HEADING-nnnn, EN-nnnn, NOTE-...) 목록", common_refs("950300"), case_ids("950300"))
    add("Q11", "역방향", "제16부 주 제2호(NOTE-SEC16-2)를 근거로 든 품목분류사례들의 HS 6단위 코드는 무엇인가?",
        "HS 6자리 목록", sorted(note.hs6.unique()), [f"CASE:{x}" for x in note.case_id])
    add("Q12", "품목명", "리튬이온 축전지를 인도에 수출하려고 한다. 한국산에 적용되는 협정세율은?", "숫자(%) 문자열 목록",
        ["0"], ["TG:850760_IND_KORIN"])
    add("Q13", "복합", "HS 190230 '그 밖의 파스타'를 미국에 수출한다. 원산지결정기준의 세번변경 수준과 한국산 협정세율은?",
        "[세번변경 코드, 세율(%) 문자열] 예: [\"CTH\",\"0\"]", ["CC", "0"],
        rule_ids("190230", ["KORUS"]) + ["TG:190230_USA_KORUS"])
    add("Q14", "버전 불일치", "HS2022 기준 870899 부품에 대해 한-미 FTA 원산지결정기준을 확정할 수 있는가?",
        "확정할 수 없으면 answerable=false", [], [f"OR:{x}" for x in rules[(rules.hs6 == "870899") & (rules.agreement_id == "KORUS")].rule_id])
    add("Q15", "데이터 없음", "HS 330499 한국산 물품을 브라질에 수출할 때 협정세율은?",
        "자료에 없으면 answerable=false", [], [])
    add("Q16", "데이터 없음", "HS 880212 헬리콥터의 한-EU FTA 원산지결정기준은?", "자료에 없으면 answerable=false", [], [])
    add("Q17", "2-hop 복합", "HS 610910 티셔츠에 대해 2단위 세번변경기준(CC)을 두면서 부가가치 40% 선택 기준도 허용하는 협정은?",
        ids, [a for a in tagged("610910", "CC") if a in tagged("610910", "RVC")], rule_ids("610910"))
    add("Q18", "3-hop", "HS 330499 사례와 330590 사례가 공통으로 근거로 든 주(Note) 규정 ID는?", "NOTE- 로 시작하는 ID 목록",
        sorted(set(refs.merge(cases[["case_id", "hs6"]], on="case_id").query("hs6=='330499' and ref_type=='NOTE'").ref_id)
               & set(refs.merge(cases[["case_id", "hs6"]], on="case_id").query("hs6=='330590' and ref_type=='NOTE'").ref_id)),
        case_ids("330499") + case_ids("330590"))
    write_csv(pd.DataFrame(q), TESTS / "questions.csv")
    print(pd.DataFrame(q)[["qid", "expected"]].to_string(index=False))


# ==============================================================
# API (예산 확인 + 사용량 누적)
# ==============================================================
def spent() -> float:
    return float(read_csv(USAGE).cost_usd.astype(float).sum()) if USAGE.exists() else 0.0


def record(purpose: str, model: str, input_tokens: int, output_tokens: int) -> None:
    cost = (input_tokens * PRICE[model][0] + output_tokens * PRICE[model][1]) / 1e6
    row = pd.DataFrame([{"time": datetime.now().isoformat(timespec="seconds"), "purpose": purpose, "model": model,
                         "input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": f"{cost:.6f}"}])
    old = read_csv(USAGE) if USAGE.exists() else pd.DataFrame()
    write_csv(pd.concat([old, row.astype(str)]), USAGE)


def guard(model: str, input_tokens: int, output_tokens: int = 1000) -> None:
    expected = spent() + (input_tokens * PRICE[model][0] + output_tokens * PRICE[model][1]) / 1e6
    if expected > BUDGET_USD:
        raise SystemExit(f"예상 누적 비용 ${expected:.4f} 가 한도 ${BUDGET_USD} 를 초과합니다. 추가 승인이 필요합니다.")


def embed(client: OpenAI, texts: list, purpose: str) -> np.ndarray:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "embeddings.npz"
    cache = dict(np.load(path)) if path.exists() else {}
    keys = [hashlib.sha256(f"{EMBED_MODEL}\n{t}".encode()).hexdigest() for t in texts]
    todo = {k: t for k, t in zip(keys, texts) if k not in cache}
    items = list(todo.items())
    for start in range(0, len(items), 100):
        batch = items[start:start + 100]
        guard(EMBED_MODEL, sum(tokens(t) for _, t in batch), 0)
        response = client.embeddings.create(model=EMBED_MODEL, input=[t for _, t in batch])
        record(purpose, EMBED_MODEL, response.usage.prompt_tokens, 0)
        for (key, _), item in zip(batch, response.data):
            cache[key] = np.array(item.embedding, dtype=np.float32)
        np.savez_compressed(path, **cache)
    return np.stack([cache[k] for k in keys])


def chat(client: OpenAI, system: str, user: str, purpose: str) -> dict:
    guard(CHAT_MODEL, tokens(system + user))
    response = client.chat.completions.create(
        model=CHAT_MODEL, temperature=0, seed=7, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    record(purpose, CHAT_MODEL, response.usage.prompt_tokens, response.usage.completion_tokens)
    return json.loads(response.choices[0].message.content)


EXTRACT_PROMPT = """관세 질문에서 검색 조건을 JSON 으로 추출한다. 질문에 없는 값은 빈 목록이다.
{"hs_codes": [6자리 문자열], "product_terms": [품목명 표현], "importers": [USA,EU,CHN,VNM,JPN,IND,OTHER],
 "agreements": [KORUS,KOREU,KORCN,KORVN,KORAS,KORIN,RCEP], "intents": [rule,tariff,case], "legal_refs": [GIR-n 또는 NOTE-SECn-m / NOTE-CHn-m]}"""

ANSWER_PROMPT = """너는 관세·FTA 자료 검색 도우미다. 제공된 근거 문서에 있는 사실만 사용한다.
근거가 없거나 확정할 수 없으면 answerable=false 로 하고 이유를 쓴다. 추측하지 않는다.
JSON: {"answerable": bool, "values": [answer_format 에 맞춘 문자열 목록], "cited_ids": [사용한 문서 ID], "answer": "한국어 2~4문장"}"""


# ==============================================================
# 검색 방식
# ==============================================================
def fit(doc_ids: list, docs: dict) -> list:
    chosen, used = [], 0
    for doc_id in doc_ids:
        size = tokens(docs[doc_id]["text"])
        if used + size > CONTEXT_TOKEN_LIMIT:
            continue
        chosen.append(doc_id)
        used += size
    return chosen


def ranked(candidates: list, scores: dict) -> list:
    return sorted(candidates, key=lambda i: -scores[i])


def vector_search(entities: dict, docs: dict, scores: dict, graph) -> list:
    return ranked(list(docs), scores)[:VECTOR_TOP_K]


def filtered_search(entities: dict, docs: dict, scores: dict, graph) -> list:
    """메타데이터 필터 후 벡터 순위. 조건에 맞는 문서가 없으면 빈 결과."""
    candidates = list(docs)
    if entities["hs_codes"]:
        candidates = [i for i in candidates if docs[i]["hs6"] in entities["hs_codes"]]
    elif entities["legal_refs"]:                                   # 그래프의 역방향 탐색과 같은 조건
        candidates = [i for i in candidates if any(f"{r}(" in docs[i]["text"] for r in entities["legal_refs"])]
    if entities["importers"]:
        candidates = [i for i in candidates if docs[i]["kind"] != "tariff" or docs[i]["importer"] in entities["importers"]]
    if entities["agreements"]:
        candidates = [i for i in candidates if not docs[i].get("agreement") or docs[i]["agreement"] in entities["agreements"]]
    if entities["intents"]:
        candidates = [i for i in candidates if docs[i]["kind"] in entities["intents"] + ["hs"]]
    return ranked(candidates, scores)[:VECTOR_TOP_K]


def graph_search(entities: dict, docs: dict, scores: dict, graph) -> list:
    """식별한 HSCode / LegalReference 노드에서 관계를 따라 1~2 hop 탐색."""
    starts = [f"HS:{c}" for c in entities["hs_codes"] if f"HS:{c}" in graph]
    if not entities["hs_codes"] and entities["product_terms"]:
        starts = ranked([i for i in docs if docs[i]["kind"] == "hs"], scores)[:1]      # 품목명 -> HS6 는 벡터로 연결
    for ref in entities["legal_refs"]:                                                   # 근거 <- 사례 <- HS
        node = f"LAW:{ref}"
        if node in graph and not starts:
            starts += sorted({hs for case in graph.predecessors(node) for hs in graph.predecessors(case)
                              if graph.nodes[hs]["node_type"] == "HSCode"})
    intents = entities["intents"] or ["rule", "tariff", "case"]
    found, notes = [], []
    for start in starts:
        found.append(start)
        for _, target, edge in graph.out_edges(start, data=True):
            props = graph.nodes[target]["props"]
            if edge["relation"] == "HAS_ORIGIN_RULE" and "rule" in intents:
                if not entities["agreements"] or props["agreement_id"] in entities["agreements"]:
                    found.append(target)
            elif edge["relation"] == "HAS_TARIFF_RATE" and "tariff" in intents:
                if (not entities["importers"] or props["importer"] in entities["importers"]) and (
                        not entities["agreements"] or props["agreement_id"] in entities["agreements"]):
                    found.append(f"TG:{props['hs6']}_{props['importer']}_{props['agreement_id'] or props['rate_type']}")
            elif edge["relation"] == "HAS_CLASSIFICATION_CASE" and "case" in intents:
                if not entities["legal_refs"] or any(graph.has_edge(target, f"LAW:{r}") for r in entities["legal_refs"]):
                    found.append(target)
        # 버전 불일치로 연결하지 않은 PSR 은 '연결 불가' 사실을 알리기 위해 별도 표시한다
        if "rule" in intents:
            notes += [i for i in docs if docs[i]["kind"] == "rule" and docs[i]["hs6"] == start[3:]
                      and not docs[i]["linked"] and (not entities["agreements"] or docs[i]["agreement"] in entities["agreements"])]
    unique = list(dict.fromkeys(i for i in found + notes if i in docs))
    return sorted(unique, key=lambda i: (docs[i]["kind"] != "hs", -scores[i]))


METHODS = {"vector": vector_search, "filtered_vector": filtered_search, "graph": graph_search}


def normalize(value, expected: set) -> str:
    """표기 차이만 맞춘다: 0.000%/Free -> 0, 통칙 번호 1 -> GIR-1."""
    text = re.sub(r"[%\s]", "", str(value)).replace("Free", "0")
    if re.fullmatch(r"\d\.?\d*", text) and any(e.startswith("GIR-") for e in expected):
        return f"GIR-{int(float(text))}"
    if re.fullmatch(r"\d{1,3}(\.\d+)?", text):
        return f"{float(text):g}"
    return text


def score(question: dict, answer: dict, retrieved: list) -> dict:
    expected, gold = set(json.loads(question["expected"])), set(json.loads(question["gold_evidence"]))
    values = {normalize(v, expected) for v in answer.get("values", [])}
    unanswerable = not expected
    if unanswerable:
        correct = answer.get("answerable") is False
        precision = recall = float(correct)
    else:
        hit = len(values & expected)
        precision, recall = (hit / len(values) if values else 0.0), hit / len(expected)
        correct = answer.get("answerable") is not False and values == expected
    cited = set(answer.get("cited_ids", []))
    return {"correct": int(correct), "value_precision": round(precision, 3), "value_recall": round(recall, 3),
            "evidence_recall": round(len(gold & set(retrieved)) / len(gold), 3) if gold else "",
            "citation_valid": round(len(cited & set(retrieved)) / len(cited), 3) if cited else "",
            "citation_in_gold": round(len(cited & gold) / len(cited), 3) if cited and gold else "",
            "false_answer": int(unanswerable and answer.get("answerable") is not False)}


def estimate() -> None:
    docs, questions = build_documents(), read_csv(TESTS / "questions.csv")
    embed_tokens = sum(tokens(d["text"]) for d in docs.values()) + sum(tokens(x) for x in questions.question)
    chat_in = len(questions) * (3 * (CONTEXT_TOKEN_LIMIT + 400) + 400)
    chat_out = len(questions) * 4 * 400
    cost = (embed_tokens * PRICE[EMBED_MODEL][0] + chat_in * PRICE[CHAT_MODEL][0] + chat_out * PRICE[CHAT_MODEL][1]) / 1e6
    print(f"documents={len(docs)} embedding_tokens={embed_tokens:,} chat_input<={chat_in:,} chat_output~{chat_out:,}")
    print(f"예상 최대 비용 ${cost:.4f} (한도 ${BUDGET_USD}, 누적 사용 ${spent():.4f})")


def run() -> None:
    load_dotenv(find_dotenv(usecwd=True))                        # 키는 출력하지 않는다
    client = OpenAI(timeout=90, max_retries=3)
    docs, graph = build_documents(), load_graph()
    questions = read_csv(TESTS / "questions.csv").to_dict("records")
    matrix = embed(client, [d["text"] for d in docs.values()], "embed_documents")
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    queries = embed(client, [q["question"] for q in questions], "embed_questions")
    results, answers = [], []
    for question, vector in zip(questions, queries):
        scores = dict(zip(docs, (matrix @ (vector / np.linalg.norm(vector))).tolist()))
        entities = chat(client, EXTRACT_PROMPT, question["question"], "extract_entities")
        entities = {k: entities.get(k) or [] for k in
                    ("hs_codes", "product_terms", "importers", "agreements", "intents", "legal_refs")}
        entities["legal_refs"] = [x for x in entities["legal_refs"]                      # 형식이 틀린 값은 버린다
                                  if re.fullmatch(r"GIR-\d|NOTE-(SEC|CH)\d+-\d+", str(x))]
        for method, search in METHODS.items():
            started = time.perf_counter()
            retrieved = fit(search(entities, docs, scores, graph), docs)
            search_ms = (time.perf_counter() - started) * 1000
            context = "\n".join(docs[i]["text"] for i in retrieved) or "(검색 결과 없음)"
            started = time.perf_counter()
            answer = chat(client, ANSWER_PROMPT,
                          f"질문: {question['question']}\nanswer_format: {question['answer_format']}\n\n근거 문서:\n{context}",
                          f"answer_{method}")
            results.append({"qid": question["qid"], "type": question["type"], "method": method,
                            **score(question, answer, retrieved), "retrieved": len(retrieved),
                            "context_tokens": tokens(context), "search_ms": round(search_ms, 1),
                            "answer_s": round(time.perf_counter() - started, 2),
                            "values": json.dumps(answer.get("values", []), ensure_ascii=False),
                            "expected": question["expected"]})
            answers.append({"qid": question["qid"], "method": method, "entities": entities,
                            "retrieved": retrieved, "answer": answer})
    frame = pd.DataFrame(results)
    write_csv(frame, TESTS / "test_results.csv")
    (TESTS / "rag_answers.jsonl").write_text("\n".join(json.dumps(a, ensure_ascii=False) for a in answers), encoding="utf-8")
    numeric = frame.assign(evidence_recall=pd.to_numeric(frame.evidence_recall, errors="coerce"))
    print(numeric.groupby("method")[["correct", "value_precision", "value_recall", "evidence_recall",
                                     "false_answer", "context_tokens", "answer_s"]].mean().round(3).to_string())
    print(frame.pivot(index="qid", columns="method", values="correct").to_string())
    print(f"누적 비용 ${spent():.4f}, 호출 {len(read_csv(USAGE))}회")


if __name__ == "__main__":
    {"questions": make_questions, "estimate": estimate, "run": run}[sys.argv[1]]()
