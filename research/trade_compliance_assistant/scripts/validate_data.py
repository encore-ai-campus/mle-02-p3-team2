"""전처리 CSV 품질·연결 검증. 결과는 tests/validation_results.csv 에 저장한다."""

import pandas as pd

from poc_config import PROCESSED, TESTS, read_csv, write_csv

FILES = {"hs_codes": ["hs_code"], "tariff_rates": ["tariff_id"], "origin_rules": ["rule_id"],
         "classification_cases": ["case_id"], "legal_references": ["case_id", "ref_id"]}


def main() -> None:
    results = []

    def add(check, value, basis=""):
        results.append({"check": check, "value": value, "basis": basis})

    data = {name: read_csv(PROCESSED / f"{name}.csv") for name in FILES}
    for name, keys in FILES.items():
        frame = data[name]
        add(f"{name}.rows", len(frame))
        add(f"{name}.duplicate_keys", int(frame.duplicated(keys).sum()), "+".join(keys))
        empty = {c: int((frame[c] == "").sum()) for c in frame.columns if (frame[c] == "").any()}
        add(f"{name}.empty_values", ";".join(f"{c}={n}" for c, n in empty.items()))

    hs = data["hs_codes"]
    add("hs.digit_counts", ";".join(f"{k}={v}" for k, v in hs.digits.value_counts().sort_index().items()))
    add("hs.leading_zero_codes", int(hs.hs_code.str.startswith("0").sum()), "문자열 보존 확인")
    add("hs.non_numeric", int((~hs.hs_code.str.fullmatch(r"\d+")).sum()))

    targets = set(read_csv(PROCESSED / "target_hs6.csv").hs6)
    linked_rules = data["origin_rules"][data["origin_rules"].version_link_status != "changed_not_linked"]
    sets = {"tariff": set(data["tariff_rates"].hs6), "origin_rule": set(linked_rules.hs6),
            "case": set(data["classification_cases"].hs6)}
    for name, values in sets.items():
        add(f"link.target_hs6_with_{name}", f"{len(values & targets)}/{len(targets)}",
            "대상 HS6 중 해당 데이터가 연결된 코드 (대상은 사례 보유 기준 선정이므로 case 는 정의상 100%)")
    add("link.target_hs6_with_all_three", f"{len(targets & set.intersection(*sets.values()))}/{len(targets)}")

    rules = data["origin_rules"]
    add("psr.version_link_status", ";".join(f"{k}={v}" for k, v in rules.version_link_status.value_counts().items()))
    per_agreement = rules.groupby("agreement_id").hs6.nunique()
    add("psr.hs6_by_agreement", ";".join(f"{k}={v}/{len(targets)}" for k, v in per_agreement.items()))
    add("psr.listed_code_equals_query", f"{int((rules.listed_code == rules.hs6).sum())}/{len(rules)}",
        "포털이 돌려준 품목번호가 조회한 HS6 와 같은 행")

    coverage = read_csv(PROCESSED / "tariff_coverage.csv")
    for row in coverage.to_dict("records"):
        add(f"link.tariff_hs6_vs_hs2022.{row['importer']}", f"{row['hs6_matched_hs2022']}/{row['distinct_hs6']}",
            "국가 관세율표 전체의 고유 HS6 중 관세청 HS 6단위 목록에 있는 비율")

    cases = read_csv(PROCESSED / "case_list_all.csv")
    recent = cases[cases.decision_date >= "20220101"]
    add("link.recent_cases_parsed_to_hs2022", f"{int((recent.hs6_in_hs2022 == 'True').sum())}/{len(recent)}",
        "2022년 이후 목록 사례 중 결정세번이 단일 코드이고 HS2022 6단위에 있는 비율 (나머지는 복수세번 표기 등)")
    add("legal.cases_with_reference", f"{data['legal_references'].case_id.nunique()}/{len(data['classification_cases'])}")
    add("legal.distinct_references", data["legal_references"].ref_id.nunique())

    write_csv(pd.DataFrame(results), TESTS / "validation_results.csv")
    for row in results:
        print(row["check"], "=", row["value"])


if __name__ == "__main__":
    main()
