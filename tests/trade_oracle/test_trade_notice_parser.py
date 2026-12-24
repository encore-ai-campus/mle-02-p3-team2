"""변경고시 파서의 연번 분리·삭제 고시·종전공문 식별 회귀 시험 (실제 원천 PDF).

원천 PDF 는 Git 에 없어 파일이 있는 PC 에서만 실행한다. DB·API 는 쓰지 않는다.
  uv run pytest tests/trade_oracle/test_trade_notice_parser.py -q
"""

import re                                                                                                         # 첫머리 반복 확인
from datetime import date                                                                                         # 발급일 비교

import pytest                                                                                                     # Fixture·marker

from trade_compliance_assistant.tools.data_pipeline import document_parsers as parsers
from trade_compliance_assistant.tools.data_pipeline import source_catalog
from trade_compliance_assistant.tools.data_pipeline.load_documents import build_decisions

pytestmark = pytest.mark.skipif(not source_catalog.NOTICE_FILE.is_file(), reason="변경고시 원천 PDF 가 없는 환경")

RECOVERED = {538: 537, 546: 545, 567: 566, 601: 600, 658: 657}                                                    # 놓쳤던 연번: 본문이 섞였던 앞 연번


@pytest.fixture(scope="module")
def notice():
    return parsers.parse_notice(source_catalog.NOTICE_FILE)


def text_of(notice, number):
    entry = notice["entries"][number]
    return notice["body"][entry["start"]:entry["end"]]


def test_every_listed_entry_has_its_own_body(notice):
    assert sorted(notice["index"]) == list(range(1, 686))
    assert sorted(notice["entries"]) == list(range(1, 686))
    spans = [(notice["entries"][n]["start"], notice["entries"][n]["end"]) for n in range(1, 686)]
    assert all(end <= following for (_, end), (following, _) in zip(spans, spans[1:]))
    assert all(text_of(notice, n).startswith(str(n)) for n in notice["entries"])


@pytest.mark.parametrize("number", sorted(RECOVERED))
def test_recovered_entries_are_not_mixed_into_the_previous_one(notice, number):
    own, previous = parsers.squeeze(text_of(notice, number)), parsers.squeeze(text_of(notice, RECOVERED[number]))
    title = re.split(r"품목분류", own, maxsplit=1)[0]

    assert re.search(r"품목분류(변경고시|삭제\(폐지\))", own[:200])
    assert title not in previous
    assert len(re.findall(r"관세법제87조", previous)) == 1                                                            # 앞 연번에는 고시 문장이 하나뿐이다


def test_deletion_notices_keep_reason_and_are_marked_deleted(notice):
    decisions = {item["entry_no"]: item for item in build_decisions(notice)}

    for number in (546, 567, 601, 658):
        row = decisions[number]["row"]
        assert row["DECISION_STATUS_CODE"] == "DELETED" and row["DECISION_REASON"]
        assert decisions[number]["previous"] and decisions[number]["decided"] == []                               # 삭제 사유의 번호를 결정 번호로 읽지 않는다
    assert decisions[538]["row"]["DECISION_STATUS_CODE"] == "ACTIVE"
    assert decisions[538]["decided"] == ["3824.99-9090"]


def test_heading_is_not_a_prior_reference_and_column_references_are_read(notice):
    stored = [notice["entries"][n]["prior_refs"] or "" for n in notice["entries"]]

    assert not any("고시" in value for value in stored)
    assert all(len(value) <= parsers.PRIOR_REF_LIMIT for value in stored)
    assert "품목분류과-101015" not in stored[537 - 1] and "품목분류과-101015" in stored[538 - 1]
    assert "감정22701-552" in stored[567 - 1]                                                                      # 옛 기관 앞머리
    found = parsers.prior_references(text_of(notice, 409))
    assert len(found) == 50 and len(stored[409 - 1].split(", ")) < 50                                              # 컬럼 한도는 온전한 번호에서 끊는다


def test_same_number_in_different_years_stays_apart(notice):
    keys = {n: {c["ref_key"] for c in parsers.prior_citations(str(n), text_of(notice, n), None)} for n in (235, 346, 681, 440, 666)}

    assert keys[235] & keys[346] and not keys[681] & (keys[235] | keys[346])
    assert keys[440] & keys[666]


def test_undated_reference_is_never_shared():
    first = parsers.prior_citations("A", "번호 품명 종전공문 1 물품 품목분류2과-1", None)
    second = parsers.prior_citations("B", "번호 품명 종전공문 1 물품 품목분류2과-1", None)

    assert first[0]["ref_key"] != second[0]["ref_key"]
    assert first[0]["ref_label"] == "품목분류2과-1 (날짜 미확인)" and "issued_on" not in first[0]
    assert parsers.reference_dates("분석47260-90(B-03-11934, 2004.1.29)", "분석47260-90") == {date(2004, 1, 29)}
    assert parsers.reference_dates("감정22701-552(1989.02.30)", "감정22701-552") == set()                             # 없는 날짜는 보정하지 않는다


@pytest.mark.parametrize("text, number, issued", [
    ("종전공문:품목분류과-101015·품목분류과-101025(2004.07.26)", "품목분류과-101015", date(2004, 7, 26)),       # 가운뎃점으로 묶은 번호
    ("품목분류2과-7(1999-08-30)", "품목분류2과-7", date(1999, 8, 30)),
    ("(품목분류47281-12호,2000.7.10)", "품목분류47281-12", date(2000, 7, 10)),
    ("품목분류2과-9(2014..7.17.)", "품목분류2과-9", date(2014, 7, 17)),
])
def test_date_formats_used_in_the_source(text, number, issued):
    assert parsers.reference_dates(text, number) == {issued}


def test_comma_listed_number_does_not_borrow_the_next_date():
    assert parsers.reference_dates("품목분류2과-1,품목분류2과-2010(2009.12.21)", "품목분류2과-1") == set()
