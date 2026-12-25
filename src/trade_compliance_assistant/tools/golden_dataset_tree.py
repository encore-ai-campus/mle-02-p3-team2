"""트리 상담 골든셋(문항·정답 두 파일)을 멀티홉 골든셋 V2 에서 만듭니다. 모델·DB 를 부르지 않습니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.golden_dataset_tree --version v1

문항 파일에는 정답 표시가 없습니다(고를 번호는 번호 순서로만 적음). 이미 있는 버전은 덮어쓰지 않습니다.
가지 질문과 기대 판정은 AI 초안이며 사람 검토 전입니다.
"""

import argparse                                                        # 실행 인자
import csv                                                             # 원본 골든셋
import json                                                            # 문항·정답 파일
import re                                                              # 갈림 후보 번호 읽기
from pathlib import Path                                               # 파일 경로

DATA = Path(__file__).resolve().parents[1] / "docs" / "05_평가" / "골든셋"
SOURCE = DATA / "멀티홉_골든셋_V2" / "멀티홉_골든셋_V2_90건.csv"      # 원본 (읽기만 함)
TARGET = DATA / "트리상담_골든셋"                                      # 새 골든셋 폴더

# 조정용은 보고 고치는 문항, 확인용은 고친 뒤에 점수만 보는 문항. 나머지는 '전체'
TUNE = ("G02", "G03", "G04", "G05", "G08", "M01", "M05", "M06", "G17", "U04")
CHECK = ("G06", "G12", "G21", "G28", "M09", "M12", "M15", "M21", "U09", "U13")

# 직접 쓴 비교 질문. 없는 문항은 갈림 후보의 이름으로 만든다
COMPARE = {
    "G02": "냄새를 없애는 거니까 소독제 쪽이 맞는 거 아니에요?",
    "G03": "바닥이 실리콘인데 플라스틱 주방용품 쪽은 아닌가요?",
    "G04": "고무 느낌이 나는데 고무 제품 쪽으로 가야 하나요?",
    "G05": "보청기에 쓰는 거니까 보청기 부분품 쪽이 맞지 않나요?",
    "G08": "청소할 때 쓰는데 청소용품이나 플라스틱 제품 쪽은 아닌가요?",
    "M01": "기둥이 금속인데 금속 구조물 쪽이 아닌가요?",
    "M05": "인형이니까 장난감 쪽이 맞는 거 아니에요?",
    "M06": "음료를 뽑아 주니까 펌프 쪽이 아닌가요?",
    "G17": "스웨터나 풀오버 쪽이랑은 뭐가 달라요?",
    "U04": "설탕이 제일 많은데 설탕과자 쪽은 아닌가요?",
    "G06": "렌즈가 틀에 끼워져 있는지에 따라 번호가 달라지나요?",
    "G12": "칼슘 가루니까 광물 쪽이 맞지 않나요?",
    "G21": "수납함이니까 가방이나 보관 용기 쪽은 아닌가요?",
    "G28": "트레일러에 다는 거니까 차량 부분품 쪽이 맞지 않나요?",
    "M09": "마실 수도 있는데 음료 쪽은 아닌가요?",
    "M12": "복합기에 쓰는 거니까 프린터 부분품 쪽이 아닌가요?",
    "M15": "진열대니까 가구 쪽이 맞지 않나요?",
    "M21": "메달이니까 금속 제품 쪽이 아닌가요?",
    "U09": "발효해서 만든 술 쪽이랑은 뭐가 달라요?",
    "U13": "마루판이면 바닥재 쪽이 맞지 않나요?",
}
# 실제로 헷갈릴 만한 틀린 번호(품목번호표에 있는 번호). 없는 문항은 갈림 후보의 번호를 그대로 씀
WRONG = {
    "G02": ("3808940000", "3507909000"), "G03": ("3924100000",), "G04": ("4016999000",), "G05": ("9021909000",),
    "G08": ("3924909000",), "M01": ("7308909000", "3926909000"), "M05": ("9503003411", "6307909000"),
    "M06": ("8413190000", "3924100000"), "G17": ("6110301000",), "U04": ("1806321000", "1704902090"),
    "G06": ("9002909090",), "G12": ("2836500000",), "G21": ("4202922000", "4819200000"), "G28": ("8544422090", "870899"),
    "M09": ("2008192000", "2202999000"), "M12": ("8443991000", "4819400000"), "M15": ("9403609090", "7326200000"),
    "M21": ("4421999090", "8306290000"), "U09": ("2206009090",), "U13": ("4409292000", "4418759000"),
}

# 번호를 정하는 사실이 첫 질문에 전혀 없어, 첫 질문만으로는 정답 호를 기대할 수 없는 문항 (첫 질문 점수를 따로 냄)
HIDDEN = {
    "M05": "번호를 정하는 재료(데워 쓰는 돌 구슬)가 첫 질문에 없음",
    "U12": "실제 물품이 풀이 자라는 씨앗이라는 사실이 첫 질문에 없음",
    "M35": "세트의 성격을 정하는 펠트 팁 펜이 첫 질문에 없음",
}
# 단계별 대화에서 사용자가 두 번째로 말하는 사실 (원본의 답할 사실에서 하나만 골라 말투로 옮김)
TOLD = {
    "G02": "계면활성제랑 효소가 들어 있고 얼룩과 냄새를 닦아 내는 세정제래요.", "G03": "전부 스테인리스강으로 만든 거래요.",
    "G04": "식품용 실리콘으로 만든 거래요.", "G05": "USB로 전원을 받아서 보청기 충전지만 충전하는 기기래요.",
    "G08": "바퀴가 달려 있어서 양동이 두 개를 싣고 밀고 다니는 카트래요.", "M01": "지붕이랑 옆면이 폴리에스테르 천이고 접어서 들고 다닌대요.",
    "M05": "안에 데워 쓰는 돌 구슬 주머니가 들어 있대요.", "M06": "안에 스테인리스강 드럼 두 개가 있고 거기에 음료를 담는대요.",
    "G17": "폴리에스테르로 짠 편물이래요.", "U04": "속을 채우지 않은 80g짜리 밀크초콜릿이래요.",
    "G06": "광학유리로 만들었고 틀에는 안 끼워져 있대요.", "G12": "석회석 가루에 비타민이랑 식물성 단백질을 섞은 거래요.",
    "G21": "폴리에스테르 부직포를 꿰매서 만들고 안에 판지를 넣은 거래요.", "G28": "12볼트용이고 플라스틱 케이스에 금속 단자가 든 플러그래요.",
    "M09": "코코넛 과육 추출물에 물이랑 유화제를 넣은 요리용이래요.", "M12": "폐토너를 담는 비닐봉지에 플라스틱 마개랑 판지 상자가 같이 들어 있대요.",
    "M15": "소나무랑 합판으로 만들었고 탁자 위에 올려놓고 쓴대요.", "M21": "포플러 합판으로 만든 나무 메달이고 리본이 달려 있대요.",
    "U09": "야자 와인을 증류해서 만든 술이래요.", "U13": "참나무 원목이래요. 여러 장을 붙인 건지는 모르겠어요.",
}


# ==============================================================
# 호 → 소호·세번 → 되돌아가기 순서로 이어 묻는 대화. 3·4번째는 앞 대화를 알아야 답할 수 있는 말
# ==============================================================
def dialog(told: str) -> list[dict]:
    return [{"stage": "호", "ask": "지금 후보들은 서로 뭐가 달라요? 제일 먼저 뭘 확인해야 해요?", "needs": ""},
            {"stage": "사실", "ask": f"확인해 보니 {told} 그럼 어느 쪽을 봐야 해요?", "needs": ""},
            {"stage": "소호·세번", "ask": "그 안에서는 또 뭘로 나뉘어요?", "needs": "앞 답변에서 좁힌 쪽의 아래 번호"},
            {"stage": "되돌아가기", "ask": "아까 말한 다른 쪽은 왜 아니에요?", "needs": "첫 답변의 다른 후보와 사용자가 말한 사실"}]


CHECK_QUESTION = "정확한 재질이나 성분은 잘 모르겠어요. 무엇을 확인하면 번호를 고를 수 있어요?"


# ==============================================================
# '갈림: 3402.50(조제품) vs 3507(효소)' 에서 정답과 다른 번호와 이름을 읽음
#   10자리의 뒷부분만 적힌 것(-1000, -9000)은 호가 아니므로 뺌
# ==============================================================
def rivals(path: str, gold: list[str]) -> list[dict]:
    found: list[dict] = []

    for code, name in re.findall(r"(?<![\d.-])(\d{4}(?:\.\d{2})?(?:-\d{4})?)(?:·[\d.·-]+)?(?:\(([^)]*)\))?", path.split("갈림:")[-1]):
        plain: str = re.sub(r"\D", "", code)

        if plain[2:4] != "00" and not any(number.startswith(plain) for number in gold):
            found.append({"code": plain, "name": name})
    return found


# ==============================================================
# 원본 한 줄 → (문항, 정답)
# ==============================================================
def build(row: dict) -> tuple[dict, dict]:
    gold: list[str] = [re.sub(r"\D", "", code) for code in row["기대_10자리"].split("또는")]
    others: list[dict] = rivals(row["기대_경로"], gold)
    named: str = next((other["name"] for other in others if other["name"]), "")
    group: str = "조정용" if row["ID"] in TUNE else "확인용" if row["ID"] in CHECK else "전체"
    compare: str = COMPARE.get(row["ID"]) or (f"{named.split(',')[0]} 쪽 번호는 아닌가요?" if named else "후보들은 서로 뭐가 달라요?")
    question: dict = {"id": row["ID"], "group": group, "first_question": row["첫질문"], "facts": row["답할사실"],
                      "picks": sorted({gold[0], *(WRONG.get(row["ID"]) or (other["code"] for other in others))}),
                      "ask_unknown": CHECK_QUESTION, "ask_compare": compare}

    if row["ID"] in TOLD:
        question["dialog"] = dialog(TOLD[row["ID"]])
    answer: dict = {"id": row["ID"], "heading": gold[0][:4], "hs6": gold[0][:6], "hs10": gold, "rivals": others, "hidden": HIDDEN.get(row["ID"], ""),
                    "right_pick": "맞음", "wrong_pick": "불일치 또는 확인 필요", "basis": row["핵심근거"], "review": "사람 검토 전"}
    return question, answer


def main() -> None:
    parser = argparse.ArgumentParser(description="트리 상담 골든셋 만들기")
    parser.add_argument("--version", required=True, help="버전 이름 (예: v1)")
    version: str = parser.parse_args().version

    with SOURCE.open(encoding="utf-8-sig", newline="") as handle:
        pairs: list[tuple[dict, dict]] = [build(row) for row in csv.DictReader(line for line in handle if not line.startswith("#"))]
    TARGET.mkdir(exist_ok=True)

    for name, index in (("문항", 0), ("정답", 1)):

        with (TARGET / f"트리상담_{version}_{name}.json").open("x", encoding="utf-8") as handle:   # 있으면 오류
            json.dump({"version": version, "source": SOURCE.name, "license": "Open Government Licence v3.0 (adapted)",
                       "review": "AI 초안, 사람 검토 전", "items": [pair[index] for pair in pairs]}, handle, ensure_ascii=False, indent=1)
    print(f"{len(pairs)}문항 저장: {TARGET}")


if __name__ == "__main__":
    main()
