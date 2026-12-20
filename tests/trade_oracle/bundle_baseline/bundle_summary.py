"""묶음 쿼리 교체 전후의 DB 조회 결과를 같은 모양의 요약값으로 만든다 (행 수·ID·순서·해시).

교체 전 기준값(simple_project_baseline.json)과 교체 후 결과를 같은 함수로 요약해 비교한다.
요약값만 남기므로 원문 전체를 저장소에 넣지 않는다.
"""

import hashlib                                                                                                  # 원문·행 묶음의 변경 여부를 짧은 해시로 비교
import json                                                                                                     # 정렬된 JSON 문자열로 해시 입력을 고정
from decimal import Decimal                                                                                     # 세율 숫자를 문자열로 바꿔 직렬화
from datetime import date, datetime                                                                             # Oracle 날짜 값을 문자열로 바꿔 직렬화

VECTOR_CHUNK = ("20261211_000001", 1)                                                                           # 질문 벡터 대신 쓰는 저장 청크 (문서 ID, 청크 번호). 초안 문서 실행용 문장과 같은 방법
CASE_KEYWORD_IDS = ["20261211_000001:1", "20261211_000001:3"]                                                   # 초안 문서의 BM25 순위 예시 값
ENTRIES = [563]                                                                                                 # 질문에 적힌 연번 예시 값
RATE_QUERY = {"territories": ["KOR"], "hs6": ["330499"], "as_of": "20261218"}                                   # 세율 조회 예시 값


# ==============================================================
# 값을 JSON 으로 쓸 수 있는 형으로 바꿈 (Decimal·날짜·LOB)
# ==============================================================
def plain(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "read"):
        return value.read()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


# ==============================================================
# 값 묶음의 SHA-256 앞 16자리
# ==============================================================
def digest(value: object) -> str:
    text = json.dumps(plain(value), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ==============================================================
# 정책 객체와 관세율 원천 사전의 요약
# ==============================================================
def summarize_policy(policy, artifacts: dict[str, list[str]]) -> dict:
    return {"entry_count": len(policy.entries), "signature": digest(policy.signature),
            "artifacts": {code: list(ids) for code, ids in artifacts.items()}}


# ==============================================================
# 종류별 검색 순위 행의 요약 (순위 행 전체는 작아서 그대로 둔다)
# ==============================================================
def summarize_fused(fused: dict[str, list[dict]]) -> dict:
    return {kind: [{"chunk_id": row["chunk_id"], "vector_rank": row["vector_rank"], "keyword_rank": row["keyword_rank"],
                    "similarity": None if row["similarity"] is None else round(row["similarity"], 9),
                    "rrf_score": round(row["rrf_score"], 12), "final_rank": row["final_rank"]} for row in rows]
            for kind, rows in fused.items()}


# ==============================================================
# 결정 근거 문서 목록의 요약 (순서·ID·원문 해시·번호 항목)
# ==============================================================
def summarize_cases(documents: list[dict]) -> list[dict]:
    return [{"id": doc["id"], "locator": doc["locator"], "text_digest": digest(doc["text"]), "text_length": len(doc["text"]),
             "decision": digest(doc["decision"]), "source": digest(doc["source"])} for doc in documents]


# ==============================================================
# 세율 행의 요약 (세율 ID 순서, 구성 요소 포함 전체 해시)
# ==============================================================
def summarize_rates(rates: dict[tuple[str, str], list[dict]]) -> dict:
    return {f"{territory}:{hs6}": {"entry_ids": [row["tariff_entry_id"] for row in rows], "row_count": len(rows),
                                   "component_count": sum(len(row["components"]) for row in rows), "digest": digest(rows)}
            for (territory, hs6), rows in sorted(rates.items())}
