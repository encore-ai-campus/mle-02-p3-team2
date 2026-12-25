# 원본: simple_project_graph, sync_packages.py 로 복사
"""질문으로 무엇을 얻으려는지(의도)를 정하는 기준. 네 패키지가 같은 내용을 씁니다.

- 모델이 의도를 모두 고르고, 코드는 물품 이름이나 번호가 있는지 보고 모순만 정리합니다.
- 물품을 찾은 분류·관세율·비교 질문은 후보 검색을 건너뛰지 않습니다.
- 무엇인지 알 수 없으면 추측하지 않고 되묻습니다. 물품 이름 목록은 두지 않습니다.
"""

import re                                                              # 질문 글과 찾을 말 비교
from typing import Literal                                             # 의도 이름

Intent = Literal["classify", "tariff", "concept", "compare", "unclear", "other"]
INTENTS: tuple[str, ...] = ("classify", "tariff", "concept", "compare", "unclear", "other")
LOOKUPS = {"classify", "tariff", "compare"}                            # 물품 후보를 찾아야 하는 의도
TOPIC_OF = {"classify": "classification", "compare": "classification", "tariff": "tariff"}
NAMES_HEADER = "[품목표에서 찾은 이름]"
WORDS_MAX = 6                                                          # 품목표에서 찾아볼 말 수

INTENT_PROMPT = f"""- intents: 이 질문으로 얻으려는 것을 모두 고릅니다. 요청이 둘이면 둘 다 고르고 하나로 줄이지 마세요.
  classify: 물품·재질·상품의 품목번호를 찾습니다. 이 서비스는 물품의 번호를 찾아 주는 곳이라, 해 달라는 말 없이 이름만 적어도 classify 입니다.
    종류가 넓은 이름, 정보가 부족한 물품, 처음 보는 상품명이나 상표여도 사고팔 수 있는 물건이면 classify 이고, goods 와 components 에 그 이름을 적습니다.
    번호의 하위 번호나 그 번호가 어떤 물품인지 묻는 것도 classify 입니다.
  tariff: 물품이나 번호의 관세율·수입 세금을 묻습니다. 번호는 묻지 않고 세금만 물으면 tariff 만 고릅니다.
  concept: 제도·규정·용어·절차가 무엇인지 설명해 달라고 합니다. 물품 정보가 부족하다는 이유로 고르지 마세요.
  compare: 둘 이상의 물품이나 번호가 분류에서 어떻게 다른지 묻습니다.
  unclear: 업무 질문일 수 있지만 어떤 물품인지, 무엇이 궁금한지 알 수 없어 되물어야 합니다. 가리키는 것이 없는 말이나, 모든 물품에 쓰는 말만 있을 때입니다.
    이때 goods 와 components 는 비워 두고 다른 의도와 함께 고르지 마세요.
  other: 무역·물품 분류와 관계없는 부탁입니다(생활 정보, 요리법, 번역, 코딩 등). 물건 이름만 적힌 질문은 other 가 아닙니다.
  질문 뒤에 사용자가 답한 사실이나 이번 차례가 붙어 있으면 첫 질문과 합쳐 한 상담으로 봅니다.
    첫 질문이 불명확했어도 뒤의 사실로 물품을 알 수 있으면 classify 입니다. 이번 차례에 다른 것을 더 물어도 첫 질문의 의도를 버리지 않습니다.
  {NAMES_HEADER} 이 붙어 있으면 질문 속 말이 실제 물품 이름인지 볼 때 참고만 하세요. 글자가 우연히 겹친 이름일 수 있습니다."""

UNCLEAR_ANSWER = """어떤 물품인지, 무엇이 궁금한지 조금만 더 알려 주세요.

아래 입력창에 물품 이름을 쓰면 후보 번호를 찾아 드려요. 이름만 써도 되고, 재질이나 쓰임을 함께 쓰면 더 정확해요.

- 번호를 찾을 때: 물품 이름 (예: 스테인리스 물병)
- 관세율이 궁금할 때: 물품 이름이나 번호와 관세율 (예: 스테인리스 물병 관세율)
- 제도나 용어가 궁금할 때: 궁금한 말 (예: 원산지증명서가 뭐예요?)"""


# ==============================================================
# 모델이 고른 의도의 모순을 정리함
#   named: 물품 이름이나 품목번호를 찾았는지 / procedure: 물품 없는 FTA·관세 절차 질문인지
#   chosen 이 비면(모델 실패) 빈 목록을 돌려주고, 호출한 쪽은 의도 없이 기존 흐름을 씀
# ==============================================================
def settle_intents(chosen: list[str], named: bool, has_code: bool, procedure: bool) -> list[str]:
    found: list[str] = [name for name in INTENTS if name in chosen]

    if not found:
        return []
    if procedure:
        return ["concept"]
    if has_code and not LOOKUPS & set(found):                          # 번호를 적은 질문은 그 번호를 찾아봄
        found = ["classify", *found]
    if named and LOOKUPS & set(found):
        dropped: set[str] = {"unclear", "other"} | ({"classify"} if "compare" in found else set())   # 비교는 양쪽 번호를 찾는 일을 포함함
        return [name for name in found if name not in dropped]
    if "concept" in found:
        return ["concept"]
    if found == ["other"]:
        return ["other"]
    return ["classify"] if named else ["unclear"]                      # 물품을 찾았으면 검색하고, 못 찾았으면 되물음


# ==============================================================
# 의도에 맞춘 검색 주제. 설명만 요청하면 규정만 찾고, 물품 질문은 분류·관세율 주제가 빠지지 않게 함
# ==============================================================
def topics_for(intents: list[str], topics: list[str]) -> list[str]:
    if intents == ["concept"]:
        return ["rule"]
    needed: list[str] = [TOPIC_OF[name] for name in intents if name in TOPIC_OF] + (["rule"] if "concept" in intents else [])
    return list(dict.fromkeys([*topics, *needed]))


def is_unclear(analysis: dict | None) -> bool:
    """되물어야 하는 질문인지 (State 에 담긴 분석 dict)."""
    return (analysis or {}).get("intents") == ["unclear"]


def needs_names(intents: list[str]) -> bool:
    """품목표에서 이름을 찾아 한 번 더 볼 질문인지. 의도가 분명하면 DB 와 모델을 더 부르지 않음."""
    return intents in (["unclear"], ["other"])


def words_to_find(question: str, words: list[str]) -> list[str]:
    """품목표에서 찾을 말. 한 글자는 아무 이름에나 걸리므로 질문이 그 한 글자뿐일 때만 씀."""
    whole: str = re.sub(r"[\s.?!~]", "", question)
    return [word for word in dict.fromkeys(words) if len(word) > 1 or word == whole][:WORDS_MAX]
