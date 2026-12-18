"""실제 Neo4j(읽기 전용 RETURN 쿼리)로 replay.cypher 의 쿼리 블록·바인드 치환·결과·실패 기록을 확인한다.

TRADE_NEO4J_INTEGRATION=1 일 때만 실행한다. 데이터를 읽거나 바꾸는 쿼리는 쓰지 않고(리터럴 RETURN 만 사용)
Mock 도 쓰지 않는다. 기록 파일은 임시 폴더에만 만든다.
"""

import datetime
import logging
import os
import re

import pytest

from common.neo4j_connection import create_neo4j_driver
from common.neo4j_db_session import Neo4jDbSession
from common.query_log_config import CYPHER_FILE_LOGGER_NAME, attach_cypher_file_handler, log_request

pytestmark = pytest.mark.skipif(os.environ.get("TRADE_NEO4J_INTEGRATION") != "1", reason="실제 Neo4j 시험(TRADE_NEO4J_INTEGRATION=1)")

MAPPER = """// name: ok
RETURN $text AS text, $number AS number, $items AS items, $day AS day, $note AS note, size($vector) AS dimensions

// name: with_password
RETURN $password AS password

// name: broken
RETURN
"""


@pytest.fixture
def session(tmp_path):
    (tmp_path / "probe.cypher").write_text(MAPPER, encoding="utf-8")
    driver = create_neo4j_driver()
    yield Neo4jDbSession(mapper_root=tmp_path, driver=driver, database=os.getenv("NEO4J_DATABASE") or None, cypher_log_mode="none")
    driver.close()
    target = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
    for handler in list(target.handlers):
        target.removeHandler(handler)
        handler.close()


def test_replay_cypher_records_inline_values_result_and_failure(session, tmp_path):
    log_path = tmp_path / "replay.cypher"
    vector = [round(0.001 * index, 6) for index in range(1536)]
    params = {"text": "it's \"quoted\"", "number": 7, "items": ["A", 2, None], "day": datetime.date(2026, 12, 18),
              "note": "한글", "vector": vector}

    with log_request("trade_compliance_assistant", "replay_test", "RAG", "질문"):
        attach_cypher_file_handler(log_path)
        rows = session.select_list("probe.ok", params)                                                           # 실제 실행은 기존 바인드 방식
        assert rows[0]["dimensions"] == 1536 and rows[0]["text"] == params["text"]
        session.select_list("probe.with_password", {"password": "secret-value"})
        with pytest.raises(Exception) as caught:                                                                 # 실패해도 예외는 그대로 전달된다
            session.select_list("probe.broken")
    text = log_path.read_text(encoding="utf-8")

    assert re.search(r"QUERY \[probe\.ok\] SEQ=1 REQUEST_ID=\w{12}", text)
    assert "'it\\'s \"quoted\"'" in text or "\"it's \\\"quoted\\\"\"" in text or "it\\'s" in text            # 따옴표가 이스케이프된 문자열 리터럴
    assert "date('2026-12-18')" in text and "['A', 2, null]" in text                                         # 날짜·리스트 리터럴
    long_line = max(text.splitlines(), key=len)
    assert len(re.findall(r"\d\.\d+|\b0\b", long_line)) >= 1536 and "0.001" in long_line                     # 1536차원 벡터를 생략하지 않는다
    assert re.search(r"RESULT \[probe\.ok\] rows=1 elapsed_ms=\d+\.\d+ SEQ=1 REQUEST_ID=\w{12}", text)
    assert "secret-value" not in text                                                                        # 민감 키 마스킹 유지
    assert "NOT REPRODUCIBLE" in text and "masked parameters" in text                                        # 치환 불가 시 재실행 제한 표시
    assert re.search(r"FAILED \[probe\.broken\]: \w+ code=Neo\.ClientError\.Statement\.SyntaxError elapsed_ms=\d+\.\d+ SEQ=3 REQUEST_ID=\w{12}", text)
    assert text.count("QUERY [") == 3 and text.count("RESULT [") == 2 and text.count("FAILED [") == 1
    assert "REQUEST END" in text and "QUERY_COUNT : 3" in text
    assert caught.value is not None
