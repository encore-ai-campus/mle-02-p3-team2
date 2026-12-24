"""로컬 RAGAS 채점 설정: 화면과 일괄 평가가 같은 출력 한도를 읽고, 잘린 응답을 같은 기준으로 셉니다. 모델·DB 를 부르지 않습니다."""

import pytest                                                                              # 환경변수 설정과 예외 확인

from trade_compliance_assistant.evaluation import judge_llm              # 일괄 평가 쪽
from trade_compliance_assistant.simple_project_graph import llm_provider  # 화면 쪽 (복사 원본)

MODULES = (judge_llm, llm_provider)


@pytest.mark.parametrize(("value", "expected"), [(None, 4096), ("", 4096), ("8192", 8192)])
def test_screen_and_batch_read_the_same_limit(monkeypatch: pytest.MonkeyPatch, value: str | None, expected: int) -> None:
    if value is None:
        monkeypatch.delenv("TRADE_LOCAL_JUDGE_MAX_TOKENS", raising=False)
    else:
        monkeypatch.setenv("TRADE_LOCAL_JUDGE_MAX_TOKENS", value)
    assert [module.local_max_tokens() for module in MODULES] == [expected, expected]


@pytest.mark.parametrize("value", ["0", "-1", "8k"])
def test_wrong_limit_is_rejected(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("TRADE_LOCAL_JUDGE_MAX_TOKENS", value)
    for module in MODULES:
        with pytest.raises(ValueError):
            module.local_max_tokens()


@pytest.mark.parametrize(("body", "expected"), [
    (b'{"choices":[{"finish_reason":"length"}]}', True), (b'{"choices":[{"finish_reason":"stop"}]}', False),
    (b'{"error":{"param":"max_tokens"}}', False), (b"not json", False)])
def test_truncated_response(body: bytes, expected: bool) -> None:
    assert [module.is_truncated(body) for module in MODULES] == [expected, expected]
