# 받는 방식 결정 (2026-12-22)

## 고른 방식: 10자리 하나씩 (옵션 없는 기본 실행)

- 목록형 불가: HS 없이 부르면 `result_code=99` "필수 요청변수가 누락되었습니다."
- 앞자리형 불가: `8519`(4자리), `85`(2자리) 모두 정상 응답이지만 0건
- 따라서 `hsSgn` 10자리를 한 번에 하나씩 조회한다.

## HS 목록 옵션: `--territory 20261211_000001`

- 기본값 `--territory KOR` 로는 HS 목록이 0건이었다. `TCA_TARIFF_ENTRY.IMPORT_CUSTOMS_TERRITORY_ID` 가 국가코드가 아니라 영역 ID 이기 때문이다.
- `TCA_TERRITORY` 에서 `TERRITORY_CD='KOR'` 인 ID 가 `20261211_000001` 이며 HS 10자리는 11,326개다 (읽기 전용 조회로 확인).
- 코드는 고치지 않았다. 이어받을 때도 같은 옵션을 붙인다.

## 1단계 확인 호출 (총 5번)

| 단계 | hsSgn | numOfRows | result_code | total | rows | distinct_hs |
|---|---|---|---|---|---|---|
| a | 8519811000 | 100 | 00 | 없음 | 0 | 0 |
| b | 8519 | 1000 | 00 | 없음 | 0 | 0 |
| c | 85 | 1000 | 00 | 없음 | 0 | 0 |
| d | (없음) | 1000 | 99 | 없음 | 0 | 0 |
| 추가 | 3307903000 (포털 예시) | 100 | 00 | 없음 | 2 | 1 |

- e(2페이지): 응답에 total 이 없고 b·c 가 0건이라 실행하지 않음
- f(수입 코드): 포털 문서의 수입 코드가 2 로 스크립트 기본값과 같아 실행하지 않음
- 추가 호출 이유: a~d 에 요건 행이 없어 응답 항목 이름과 파서 동작을 확인할 수 없었음

## 포털 문서 (https://www.data.go.kr/data/15101589/openapi.do)

- 호출 주소: `https://apis.data.go.kr/1220000/retrieveCcctLworCd` (스크립트는 뒤에 `/getRetrieveCcctLworCd` 를 붙여 호출하며 정상 응답)
- 요청 변수: `serviceKey`(필수), `hsSgn`(필수), `imexTpcd`(필수, 수출 1 · 수입 2)
- `numOfRows`·`pageNo`·한 페이지 최대 행 수: 페이지에 기재 없음

## 응답 항목 이름

`aplyStrtDt`, `bfhnAffcRtmTpcd`, `dcerCfrmLworCd`, `dcerCfrmLworNm`, `hsSgn`, `reqApreIttCd`, `reqApreIttNm`, `reqCfrmIstmNm`
(응답에 totalCount 없음)
