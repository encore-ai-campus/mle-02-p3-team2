"""PoC 공통 설정: 경로, 검증 대상 범위, 파일 입출력."""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]                      # PoC 루트 (상대 경로 기준)
RAW = ROOT / "data" / "raw"                                     # 원본 보존 (Git 제외)
PROCESSED = ROOT / "data" / "processed"
GRAPH = ROOT / "data" / "graph"
TESTS = ROOT / "tests"

# 수집 후보 호(4자리). 중소 수출기업 관심 품목군을 표본으로 정한 값이며 전체 HS 를 대표하지 않는다.
CANDIDATE_HEADINGS = ["3304", "3305", "2106", "1902", "1905", "8507", "8517", "3926", "9503", "6109", "9403", "8708"]

# 관세율표 파일명 일부 → (국가코드, 국가명)
TARIFF_FILES = {
    "2025년_미국_": ("USA", "미국"),
    "2025년10월_EU_": ("EU", "EU"),
    "2025년_중국_": ("CHN", "중국"),
    "2025년_베트남_": ("VNM", "베트남"),
    "2025년04월_일본_": ("JPN", "일본"),
    "2025년_인도_": ("IND", "인도"),
}

# 협정 ID → (협정명, FTA 포털 PSR 표의 국가 표기, PSR 의 HS 버전 표 머리글)
AGREEMENTS = {
    "KORUS": ("한-미 FTA", "미국", "미국"),
    "KOREU": ("한-EU FTA", "EU", "EU"),
    "KORCN": ("한-중 FTA", "중국", "중국"),
    "KORVN": ("한-베트남 FTA", "베트남", "베트남"),
    "KORAS": ("한-아세안 FTA", "아세안(ASEAN2022)", "ASEAN"),
    "KORIN": ("한-인도 CEPA", "인도", "인도"),
    "RCEP": ("RCEP", "RCEP", "RCEP"),
}

# 관세율표 컬럼명(줄바꿈 제거) → (세율 종류, 협정 ID). 여기에 없는 컬럼은 이번 PoC 범위 밖이다.
RATE_COLUMNS = {
    "USA": {"Rate of Duty 1 General기본세율": ("MFN", ""), "Rate of Duty 1 Special협정세율": ("FTA", "KORUS")},
    "EU": {"ERGA OMNES": ("MFN", ""), "한국협정세율": ("FTA", "KOREU")},
    "CHN": {"최혜국": ("MFN", ""), "잠정세율": ("PROVISIONAL", ""), "대한민국": ("FTA", "KORCN"), "대한민국_RCEP": ("FTA", "RCEP")},
    "VNM": {"MFN특혜세율": ("MFN", ""), "VKFTA베트남-대한민국": ("FTA", "KORVN"),
            "AKFTA아세안-대한민국": ("FTA", "KORAS"), "RCEP_KORRECP-대한민국": ("FTA", "RCEP")},
    "JPN": {"WTO협정": ("MFN", ""), "기본세율": ("BASE", ""), "RCEP대한민국": ("FTA", "RCEP")},
    "IND": {"기본세율": ("BASE", ""), "인도-대한민국 협정세율": ("FTA", "KORIN")},
}


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    """UTF-8 BOM CSV 저장."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def read_csv(path: Path) -> pd.DataFrame:
    """전 컬럼 문자열로 읽어 HS Code 앞자리 0 을 보존한다."""
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
