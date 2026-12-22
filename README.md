# mle-02-p3-team2
중소 수출입 기업이 상품별 관세율, FTA 적용 조건 및 품목분류 사례를 자연어로 검색하고, 관련 규정과 판단 근거를 확인할 수 있는 GraphRAG 기반 무역 업무 지원 AI 서비스.

## 처음 보는 분께: 품목분류와 관세청 품목분류 고시

### 간략 소개

- **품목분류**는 수입·수출하는 물건마다 국제 공통 번호인 **HS 코드**를 정하는 일이에요. 이 번호에 따라 관세율, FTA 협정세율, 수입 요건이 모두 달라져요.
- 번호를 정하는 기준은 **관세율표**(관세법 별표)예요. 세상의 모든 물건이 이 표 어딘가에 들어가요.
- **관세청 품목분류 고시**는 관세청이 "이 물건은 이 번호예요"라고 실제로 정해 공식 발표한 기록이에요. 정식 이름은 관세청고시 제2026-55호 「수출입물품 등에 대한 품목분류 변경고시」 별표(685건)이고, 이 프로젝트에서는 줄여서 '관세청 품목분류 고시'라고 불러요.
- 관세율표가 모든 물건에 쓰는 **지도**라면, 고시는 관세청이 그 지도 위에 직접 찍어 둔 **표시**예요. 이 서비스는 지도(관세율표)로 번호 후보를 좁히고, 표시(고시)가 있으면 근거로 함께 보여 줘요.
- 번호를 확정하지는 않아요. 법적 효력이 있는 번호는 관세청 **품목분류 사전심사**(관세법 제86조)에서 받도록 안내해요.

### 상세 소개

**HS 코드는 이렇게 읽어요.** 앞자리부터 큰 묶음에서 작은 묶음으로 좁혀져요. 6자리까지는 세계 공통이고, 한국은 뒤에 4자리를 더 붙여 10자리(HSK)로 써요. 세율은 이 10자리에 붙어요. 아래는 관세청 품목분류 고시 연번 101(볼 스플라인)의 결정 번호 8483.10-9090 을 풀어 본 예예요.

| 자리 | 이름 | 예: 8483.10-9090 | 누가 정하나 |
|---|---|---|---|
| 2자리 | 류 | 84: 제84류 원자로·보일러·기계류와 이들의 부분품 | 세계 공통 (류는 다시 21개 부로 묶여요) |
| 4자리 | 호 | 8483: 전동축, 베어링하우징, 기어, 클러치 등 | 세계 공통 |
| 6자리 | 소호 | 8483.10: 전동축과 크랭크 | 세계 공통 |
| 10자리 | HSK 세번 | 8483.10-9090: 기타 | 한국 (관세율이 붙는 단위) |

현재 데이터의 HSK 기준으로 호는 1,228개, 6자리는 5,613개, 10자리는 11,327개예요(내보내기 파일 `20261221` 기준).

**관세율표와 고시는 이렇게 달라요.**

| | 관세율표 | 관세청 품목분류 고시 |
|---|---|---|
| 무엇인가 | 관세법 별표. 해석에 관한 통칙, 부·류의 주, 류·호·소호 이름으로 이뤄져요 | 관세청이 특정 물건의 번호를 정하거나 바꿔 공식 발표한 결정이에요 |
| 어디까지 쓰나 | 모든 물건 | 고시에 나온 물건만. 결정 번호가 걸린 6자리는 384개(현재 6자리의 6.8%)예요 |
| 이 서비스에서 | 번호 후보를 좁히는 **주된 근거** | 같거나 비슷한 물건이 있을 때 덧붙이는 **뒷받침 근거** |

**정식 이름과 짧은 이름.** '변경고시'는 관세청이 원래 쓰던 번호를 바꾼 결정을 모은 고시라는 뜻이에요. 그래서 사람들이 헷갈리기 쉬운 번호가 어디인지 알려 줘요. 각 연번에는 처음 고시한 번호, 심의한 회의, 품명, 물품 설명, 결정 이유, 변경 전 번호와 결정 번호가 들어 있어요. 685건 가운데 유효 680건, 다른 고시로 바뀐 것 4건, 삭제 1건이고, 삭제된 고시는 근거로 치지 않아요.

| 쓰는 곳 | 이름 |
|---|---|
| 정식 이름 | 관세청고시 제2026-55호 「수출입물품 등에 대한 품목분류 변경고시」 별표 (685건) |
| 문서·화면 | 관세청 품목분류 고시 |
| DB | `TCA_CLSF_DCSN`(결정 유형 `CHANGE_NOTICE`), 번호는 `TCA_CLSF_DCSN_ITEM` (DB·변수 이름은 바꾸지 않았어요) |

원본은 국가법령정보센터의 별표 PDF이고, 국가의 고시라 저작권법 제7조에 따라 쓸 수 있어요([데이터 출처·수집 방법](src/trade_compliance_assistant/docs/01_프로젝트/데이터_출처_수집방법.md)).

**예: 볼 스플라인 (고시 연번 101).** 베어링볼이 들어 있으니 관세율표 문구만 보면 "볼베어링"(8482.10)으로도, 토크를 전달하는 축이니 "전동축"(8483.10)으로도 읽혀요. 관세청은 이 물건을 볼베어링 8482.10-2000 에서 전동축 8483.10-9090 으로 바꿔 고시했어요(처음 고시 제2012-38호, 결정 이유 "관세율표 '전동축(기타)'에 해당"). 이 서비스는 두 호를 후보로 두고, 8483.10 후보에 이 고시를 초록 근거 줄로 붙여 보여 줘요.

**이 서비스가 쓰는 순서.**

1. 물건 설명을 관세율표에 대어 류 → 부·류의 주 → 호 순서로 후보를 좁혀요.
2. 규정 문구가 갈리는 곳(재질, 용도, 주된 기능 등)은 예·아니요 질문으로 물어 더 좁혀요.
3. 같거나 비슷한 물건의 관세청 품목분류 고시가 있으면 근거로 함께 보여 줘요.
4. 번호에 따라오는 관세율과 수입 요건을 함께 안내해요.

**근거 배지와 연결.** 후보마다 무엇에 기댄 번호인지를 배지로 보여 줘요. 같은 물건의 고시가 있으면 **고시 일치**(초록), 비슷한 물건의 고시면 **고시 유사**(파랑), 고시 없이 관세율표 문구로만 좁혔으면 **관세율표 기준**(회색), 검증이 막혔으면 **확인 필요**(주황)예요. 판정 기준은 [품목분류 답변 근거 등급](#품목분류-답변-근거-등급)에 있어요.

**꼭 기억할 점.** 고시는 그 고시에 적힌 물건에 대한 판단이에요. 내 물건이 그 물건과 구성·기능까지 같은지는 따로 확인해야 해요. 더 자세한 비교는 [두 가지 분류 근거: 관세율표와 관세청 품목분류 고시](src/trade_compliance_assistant/docs/07_발표자료/분류근거_관세율표와_분류고시.md)에 있어요.

### 사전심사를 받을 거라면 이 서비스는 왜 필요한가요

번호를 확정하는 것은 사전심사지만, 그 전에 할 일이 많아요. 이 서비스는 **번호를 확정하는 도구가 아니라, 심사 전에 후보를 좁히고 근거를 준비하는 도구**예요.

- **대부분은 사전심사까지 가지 않아요.** 수입신고 때 수입자(또는 맡긴 관세사)가 번호를 직접 정해 신고서에 적어요. 사전심사는 번호가 애매하거나 금액이 큰 일부 물품만 신청해요. 그래서 평소 신고 준비에는 후보와 근거를 빨리 보여 주는 도구가 필요해요.
- **심사는 시간이 걸려요.** 관세평가분류원 안내 기준으로 처리 기간은 신청서를 접수한 날부터 사전심사 30일, 재심사 60일이고, 신속심사를 받으면 15일이에요. 회신을 기다리는 동안 후보 번호별 관세율·FTA 협정세율·수입 요건을 미리 보면 원가와 수입 가능 여부를 먼저 따져 볼 수 있어요.
- **신청서에 검토 번호와 분류 의견을 적는 칸이 있어요.** 사전심사는 신청서(갑지)와 물품설명서(을지), 견본을 내요. 공식 서식을 보면 신청서의 신청물품 칸에 **검토 품목번호**가 있고, 작성요령은 "신청인의 검토세번(없는 경우 0000.00-0000 기재)"이에요. 물품설명서에는 1 품명, 2 구조 및 형태, 3 기능 및 용도, 4 성분(함량) 및 제조공정, 5 제출서류 목록, 6 **신청인의 분류의견**("HS품목번호와 그 사유 등을 자유롭게 기술") 칸이 있어요. 품목별 필수 기재사항(예: 구성 원재료의 성분과 함량, 구체적인 용도)도 함께 써요.

이 서비스의 결과는 이 칸들을 채우는 재료가 돼요.

![품목분류 사전심사 신청서(갑지·을지)를 단순화한 그림: 좁힌 후보 번호는 검토 품목번호, 갈림 질문 답은 구조·기능·성분 칸, 후보 번호와 이유는 신청인의 분류의견 칸으로 들어가요](src/trade_compliance_assistant/docs/07_발표자료/사전심사_신청서_칸_그림.png)

| 서식 칸 | 이 서비스에서 가져갈 것 |
|---|---|
| 신청서 "검토 품목번호" | 서비스가 좁힌 후보 번호. 아직 모르면 0000.00-0000 으로 둘 수 있어요 |
| 물품설명서 2 구조 및 형태, 3 기능 및 용도, 4 성분(함량) 및 제조공정 | 갈림 질문에서 답한 사실(결합·포장 형태, 주된 기능, 재질·성분 등) |
| 물품설명서 6 신청인의 분류의견 | 후보 번호와 그 이유: 관세율표 규정(류·호, 부·류의 주), 같거나 비슷한 관세청 품목분류 고시, 번호가 갈리는 지점 |

서비스 결과는 초안 재료예요. 칸에 적는 사실은 내 물품의 실제 자료(성분표, 도면, 제조 공정서 등)로 확인해서 써요.

출처: [관세청 UNI-PASS 품목분류 사전심사제도 안내](https://unipass.customs.go.kr/clip/ctensrch/openULS0404009Q.do)(제출 서류, 근거 관세법 제86조·시행령 제106조), [관세평가분류원 품목분류 사전심사 신청방법](https://www.customs.go.kr/cvnci/cm/cntnts/cntntsView.do?mi=3217&cntntsId=948)(처리 기간), [품목분류사전심사 신청서 서식(별지 제1호서식 갑지·을지, 국가법령정보센터)](https://www.law.go.kr/LSW//flDownload.do?flSeq=132034107&flNm=%5B%EC%84%9C%EC%8B%9D+1%5D+%ED%92%88%EB%AA%A9%EB%B6%84%EB%A5%98%EC%82%AC%EC%A0%84%EC%8B%AC%EC%82%AC+%EC%8B%A0%EC%B2%AD%EC%84%9C)(서식 칸과 작성요령). 2026-12-22 확인.

## 무역규제 프로젝트 빠르게 찾기

| 찾는 것 | 한 줄 설명 |
|---|---|
| [품목분류 답변 근거 등급](#품목분류-답변-근거-등급) | 답변에 신뢰도 점수(%) 대신 붙이는 근거 배지(고시 일치·고시 유사·관세율표 기준·확인 필요)의 요약과 판정 기준. 확정은 품목분류 사전심사로 안내. 네 패키지에 구현됨. 상세는 [설계 문서](src/trade_compliance_assistant/docs/02_아키텍처/품목분류_근거등급_설계.md) |
| [LangGraph 흐름도 종합](src/trade_compliance_assistant/docs/02_아키텍처/LangGraph_흐름도.md) | 네 패키지 LangGraph 비교 그림·차이 표와 패키지별 흐름도 문서 4개(요약 흐름도, 노드별 작업·LLM·DB·코드 판단 주체·분기·복구를 그린 상세 흐름도). 패키지별 링크는 [아래 표](#패키지별-설계-문서-바로가기) |
| [데이터 조회 상세설계](src/trade_compliance_assistant/docs/02_아키텍처/데이터_조회_상세설계.md) | 종합 안내: 네 패키지 비교, 쿼리 색인, 패키지별 상세설계 4개 문서(`simple`·`simple_graph`·`simple_project`·`simple_project_graph`) 링크. 각 문서는 실제 SQL·Cypher를 실행 순서대로 ①~⑨ 항목으로 설명 |
| [통합 쿼리 전후 비교](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/통합쿼리_전후_비교.md) | 통합 전후 결과 동등성과 DB 호출 수·시간(질문당 DB 호출 중앙값 4 → 2), `matching_hits` 측정 |
| [최종 보고](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/최종_보고.md) | 통합 쿼리 최적화와 키워드 DB 이관 시험의 결과·결정(Kiwi+BM25 유지)·미측정 항목 요약 |
| [실행 가이드](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md) | Oracle RAG 처리 흐름, 실행 명령, 데이터, 검증, 한계 |
| [발표 대표 질문](src/trade_compliance_assistant/docs/05_평가/발표_대표질문.md) | 발표용 대표 질문 11개와 기대 답변·원문 위치·관세율 |
| [발표 구성안](src/trade_compliance_assistant/docs/07_발표자료/발표_구성안.md) | 발표 목차와 항목별 연결 문서, 검증된 구현과 진행 예정 작업의 구분 |

## 품목분류 답변 근거 등급

품목분류를 잘못하면 추징·가산세로 큰 손실이 날 수 있어요. 그래서 답변에 "정확도 87%" 같은 점수를 붙이지 않고, **근거가 얼마나 탄탄한지를 배지로** 보여 줘요. 어떤 배지든 법적 품목분류를 확정하지 않으며, 모든 답변 끝에 "분류를 확정하려면 관세청 품목분류 사전심사(관세법 제86조)를 받으세요" 안내를 붙여요. **네 패키지(`simple`·`simple_graph`·`simple_project`·`simple_project_graph`)에 구현돼 있어요**(`trade_evidence_grade_service.py`). 화면에는 A·B·C 글자 대신 배지 이름과 한 줄 설명이 보여요. 전체 기준·화면 예시는 [품목분류 근거 등급 설계](src/trade_compliance_assistant/docs/02_아키텍처/품목분류_근거등급_설계.md)에 있어요.

### 업무 정의: 이 배지가 어디에 쓰이나

**품목분류란.** 수출입 물품마다 HS 코드(국제 공통 6자리, 한국은 10자리 HSK)를 정하는 일이에요. 번호에 따라 관세율, FTA 협정세율 적용 여부, 수입 요건이 모두 달라져요.

**누가 언제 정하나.** 대부분의 수입은 수입자(또는 맡긴 관세사)가 수입신고 때 번호를 스스로 정해 신고해요. 세관은 신고를 받은 뒤 심사하거나 관세조사를 해서, 번호가 틀렸으면 바로잡아요.

**틀리면 생기는 일.** 낮은 세율 번호로 신고했다가 바로잡히면 모자란 관세를 추징당하고 가산세(과소신고는 추징세액의 10%, 중가산세는 40%까지)가 붙어요. 통관 뒤 몇 년이 지나 드러나는 경우가 많아, 그동안 수입한 물량이 한꺼번에 문제가 돼요. 실제로 LCD 모듈 88억 원, 중국산 벽돌 수억 원 같은 추징 사례가 있어요([추징 사례 조사](src/trade_compliance_assistant/docs/07_발표자료/자료조사_품목분류_추징사례.md)).

**품목분류 사전심사.** 신고 전에 번호가 애매하면 관세평가분류원장에게 신청해 법적 효력이 있는 번호를 미리 받는 제도예요(관세법 제86조). 신청서와 물품설명서(성분·용도 등), 견본이나 사진을 내요. 결과를 받은 뒤 같은 물품을 신고하면 세관이 그 번호를 적용하고, 결과에 이견이 있으면 통지 30일 안에 한 번 재심사를 요청할 수 있어요. 모든 물품을 사전심사하지는 않고, 애매하거나 금액이 큰 몇 건에 써요.

**이 AI가 맡는 일과 배지의 쓰임.**

| 업무 단계 | 이 AI가 하는 일 | 배지가 쓰이는 곳 |
|---|---|---|
| 1. 평소 수입신고 준비 | 관세율표 규정(류 → 부·류의 주 → 호)으로 후보를 좁히고, 갈림 질문으로 더 좁히고, 비슷한 관세청 품목분류 고시·관세율·수입 요건을 근거와 함께 보여 줘요 | 후보마다 근거 출처 줄([관세청 품목분류 고시] 또는 [관세율표])과 배지를 보여 줘요 |
| 2. 사전심사할 물품 고르기 | 근거가 약하거나 후보가 갈리는 물품을 알려요 | "고시 일치"가 아니면 사전심사를 권해요. "고시 일치"여도 금액이 크거나 처음 수입하는 물품이면 사전심사를 고려하라고 안내해요 |
| 3. 사전심사 신청 준비 | 물품설명서에 적어야 할 사실(포장·결합 형태, 성분, 용도), 후보 번호와 갈림 지점, 비슷한 관세청 품목분류 고시를 정리해요 | 배지가 낮은 이유와 갈림 지점이 곧 신청서에 밝혀야 할 사실이 돼요 |

**이 AI가 맡지 않는 일.** 품목번호 확정, 수입신고서 제출, 사전심사 신청 대행. 번호 확정은 사전심사, 신고와 신청은 수입자나 관세사가 해요.

### 한눈에 보기 (화면 배지)

| 내부 값 | 화면 배지 (색) | 화면 한 줄 설명 | 권하는 다음 행동 |
|---|---|---|---|
| A | 고시 일치 (초록) | 관세청이 같은 물품을 이 번호로 정한 고시가 있어요. | 고시 원문을 열어 내 물품과 재질·기능·구성이 같은지 확인한 뒤 그 번호로 신고를 검토해요. 금액이 크거나 처음 수입하는 물품이면 사전심사도 고려해요 |
| B | 고시 유사 (파랑) | 비슷한 물품을 이 번호로 정한 고시가 있어요. | 갈림 지점의 사실(포장 형태, 성분 등)을 확인해요. 그래도 번호가 갈리면 사전심사를 받아요 |
| C | 관세율표 기준 (회색) | 관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요. | 이 결과만으로 신고하지 말고, 남은 질문에 답하거나 사전심사를 받아요 |
| 보류 | 확인 필요 (주황) | 검증이 막혀서 다시 봐야 해요. | 같은 답으로 다시 답변을 받거나, 확인 질문에 답해 다시 물어요 |

### 자세히

**왜 점수(%)가 아닌가.** 지금 코드에서 나오는 숫자는 벡터 유사도와 검색 순위뿐이에요. 둘 다 글이 비슷한 정도이지 분류가 맞을 확률이 아니에요. LLM에게 확신도를 물어도 실제 정답률과 맞춰 본 적이 없어요. 보는 사람은 %를 보증으로 읽으므로, 근거 없는 숫자는 오히려 책임 문제가 돼요.

**배지를 붙이는 단위.** 후보 번호 한 건마다 붙여요. 답변 결론 아래 배지는 구성품별로 가장 높은 후보 배지를 고른 뒤 그중 가장 낮은 것이에요. 개념 질문과 번호를 직접 입력한 관세율 조회에는 붙이지 않아요.

**"고시 일치"가 되려면 8가지를 모두 채워야 해요.**

1. 이 번호가 관세청 품목분류 고시에서 나왔어요 (후보 출처에 "연번 N 결정")
2. 그 고시가 이 구성품과 같은 물품으로 연결됐고, 실제로 검색된 고시예요
3. 고시가 지금도 유효하고 이후 다시 변경되지 않았어요
4. 고시 자료에 "검토 필요"·"제외" 표시가 없어요
5. 결정 번호가 지금 번호표(HSK)에도 있어요
6. 더 물을 사실이 없어요 (단품·따로 포장한 여러 품목·비교 질문)
7. 비슷한 고시끼리 서로 다른 번호로 엇갈리지 않아요
8. 답변이 근거와 맞다고 검증됐어요 (Verification Agent 판정 `supported`)

**고시 유사·관세율표 기준·확인 필요가 되는 경우.**

| 경우 | 배지 |
|---|---|
| 고시에서 나온 번호지만 같은 물품으로 연결되지 않음, 고시가 이후 다시 변경됨, 결정 번호가 지금 번호표에 없음, 고시끼리 엇갈림 | 고시 유사 |
| 소매용 세트 후보·결합된 복합 물품·미조립 물품 (공식 판단 기준 자료가 아직 없어 사실이 다 있어도) | 최대 고시 유사 |
| 관세청 품목분류 고시 없이 규정 단계(류·주·호 이름)나 품명 검색으로 좁힌 번호, 또는 참고한 고시가 삭제된 결정 | 관세율표 기준 |
| 검증을 통과하지 못함, 포장 형태처럼 번호를 가르는 사실이 질문에 없음, 후보가 없음 | 확인 필요 |

**화면에 함께 보여 주는 것.** 후보마다 근거 출처 줄(예: "근거: 관세청 품목분류 고시 연번 278 (고시 번호, 같은 물품: 품명)" 또는 "근거: 관세율표 제XXXX호 규정 (관세청 품목분류 고시 없음)"), 분류가 갈리는 지점의 질문(류·호·6자리·10자리), 잘 모르겠다고 한 질문에 볼 서류를 보여 줘요. 답변 문장도 배지보다 강하게 말하지 않아요. "고시 일치"여도 "○○로 분류됩니다"라고 확정하지 않아요.

**한계.** "같은 물품인가"는 아직 LLM 판단이고 코드는 그 고시가 실제로 검색됐는지만 확인해요. 관세청 품목분류 고시는 관세청 품목분류 변경고시 별표 685건뿐이라 대부분의 물품은 "관세율표 기준"이 돼요. 배지와 실제 정답률의 관계는 단계별 골든셋 v2(90문항)로 잴 계획이며, 재기 전까지는 배지를 정확도로 설명하지 않아요.

## 프로젝트명

Trade Compliance Assistant (패키지명: `trade_compliance_assistant`)

## 프로젝트 설명

수입 업무 담당자가 물품을 평소 말로 설명하면, 품목분류(HS 번호) 후보와 한국 수입 관세율을 공식 자료 근거와 함께 알려 주는 서비스예요.

- **어떻게 좁히나:** 관세율표 규정(해석에 관한 통칙, 부·류의 주, 호의 용어)으로 류 → 호 → 6자리 → 10자리 순서로 좁혀요. 후보가 갈리는 곳에서는 사용자에게 사실(재질·용도·형태 등)을 묻고, 답을 받아 이어서 좁혀요.
- **무엇을 근거로 보여 주나:** 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)에 같거나 비슷한 물품이 있으면 함께 보여 주고, 후보마다 근거 배지(고시 일치·고시 유사·관세율표 기준·확인 필요)를 붙여요. 세율은 DB 조회 결과로만 보여 주고 LLM이 만들지 않아요.
- **하지 않는 일:** 법적 품목분류 확정, 외국 관세율, 용도·원산지 같은 거래별 적용 조건 판정은 하지 않아요. 확정은 관세청 품목분류 사전심사(관세법 제86조)로 안내해요.

같은 기능을 저장소와 실행 방식만 달리해 네 패키지로 만들었어요. 네 패키지는 서로 import 하지 않고, 화면과 규정 단계는 같아요.

| 패키지 | 한 줄 설명 | 특징 |
|---|---|---|
| `simple` | Oracle 기본 RAG | 경량 Multi-Agent, 벡터+BM25+RRF, SQL 정형 조회, 코드 검사 |
| `simple_graph` | Neo4j 기본 GraphRAG | 실행 중 Oracle 접속 없음, 고정 Cypher 관계 탐색 |
| `simple_project` | Oracle 실전 RAG | 위에 NeMo Guardrails, Verification Agent, 복구 1회, Langfuse 추적 |
| `simple_project_graph` | Neo4j 실전 GraphRAG | 위에 NeMo Guardrails, Verification Agent, 복구 1회, Langfuse 추적 |

자세한 소개는 [프로젝트 개요](src/trade_compliance_assistant/docs/01_프로젝트/프로젝트_개요.md)에 있어요.

## Oracle 판 (품목분류·관세, RAG·GraphRAG)

HS 코드를 몰라도 상품과 나라를 평소 말로 물으면, 공식 품목분류 결정 사례를 찾아 HS 코드 후보와 관세율을 출처와 함께 답해요.
`.env` 의 `ORACLE_*`(Oracle 패키지), `NEO4J_*`(그래프 패키지), `OPENAI_API_KEY` 가 필요해요.

```bash
uv sync --locked
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run python -m trade_compliance_assistant.simple.main "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 관세율은?"
```

네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)는 서로 import 하지 않는 독립 구현이에요. `_graph` 두 패키지는 Neo4j `TCA_` 그래프를 함께 쓰며 `.env` 의 `NEO4J_*` 가 필요해요.
문서: [패키지 문서](src/trade_compliance_assistant/docs/README.md), [실행 가이드](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md).

### 시스템 아키텍처 (2026-12-19, 개인 아카이브 `fb72c74` 기준 반영)

아래 독립 실행 구조는 소스에 반영되어 있어요. `simple_graph`·`simple_project_graph` 는 실행 중 Oracle 에 접속하지 않고 Neo4j 만 사용해요. 구현은 개인 아카이브(`darkping1980/my-project-archive`)에서 개발한 것을 옮겼고, 아래 평가·측정 결과는 그 저장소에서 측정한 것이며 이 저장소에서 다시 검증한 값이 아니에요.

상세 설계는 패키지 문서를 봐요: [프로젝트 개요](src/trade_compliance_assistant/docs/01_프로젝트/프로젝트_개요.md) · [아키텍처](src/trade_compliance_assistant/docs/02_아키텍처/시스템_아키텍처.md) · [Multi-Agent 설계](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md) ([LangGraph 실행 그래프](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md#a-실제-구현-그래프-langgraph에서-추출)) · [RAG 설계](src/trade_compliance_assistant/docs/02_아키텍처/Oracle_RAG_설계.md) · [GraphRAG 설계](src/trade_compliance_assistant/docs/02_아키텍처/Neo4j_GraphRAG_설계.md) · [Guardrails·Verification](src/trade_compliance_assistant/docs/02_아키텍처/Guardrails_Verification_설계.md) · [평가](src/trade_compliance_assistant/docs/05_평가/평가_검증결과.md) · [개발 이력](src/trade_compliance_assistant/docs/06_작업이력/개발_이력.md)

#### 패키지별 설계 문서 바로가기

| 패키지 (소스) | 실행 DB | 역할 | 데이터 조회 설계 | 데이터 조회 상세설계 | LangGraph | LangGraph 상세 | 설계 문서 폴더 |
|---|---|---|---|---|---|---|---|
| [`simple`](src/trade_compliance_assistant/simple/) | Oracle | 기본 RDB 기반 RAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple/) |
| [`simple_project`](src/trade_compliance_assistant/simple_project/) | Oracle | 실전 RDB 기반 RAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/) |
| [`simple_graph`](src/trade_compliance_assistant/simple_graph/) | Neo4j | 기본 독립 GraphRAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/) |
| [`simple_project_graph`](src/trade_compliance_assistant/simple_project_graph/) | Neo4j | 실전 독립 GraphRAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/) |

네 패키지 공통: [데이터 조회 종합 안내](src/trade_compliance_assistant/docs/02_아키텍처/데이터_조회_상세설계.md) · [LangGraph 흐름도 종합(네 패키지 비교)](src/trade_compliance_assistant/docs/02_아키텍처/LangGraph_흐름도.md) · [Multi-Agent 설계](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md) · [시스템 아키텍처](src/trade_compliance_assistant/docs/02_아키텍처/시스템_아키텍처.md)

통합 쿼리 최적화(`simple_project`·`simple_project_graph`의 벡터·RRF·상위 후보·상세 조회 통합, 질문당 DB 호출 중앙값 4 → 2)와 키워드 DB 이관(Oracle Text·Neo4j `cjk`) 시험 결과는 [최종 보고](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/최종_보고.md)에 있어요. 수치는 개인 아카이브 환경에서 측정한 값이며 이 저장소에서 다시 검증한 값이 아니에요.

실행 로그는 `logs/trade_compliance_assistant/<패키지>/<날짜>/` 의 `replay.sql`(Oracle 패키지)·`replay.cypher`(Neo4j 패키지)·`performance.log` 와 `trace.jsonl` 에 `REQUEST_ID` 로 남고(Git 제외), 터미널에는 요청 요약만 출력돼요(`LOG_LEVEL=DEBUG` 로 라이브러리 로그 표시).

데이터 구축은 두 시스템의 질의 실행과 별개예요. Oracle은 원본 업무 DB이며, Neo4j는 변환·적재로 구축해요.

```mermaid
flowchart TD
    A[(Oracle 원본 업무 DB)] --> B[업무 그래프 변환 및 관세율 JSON 생성]
    B --> C[(Neo4j 업무 그래프와 세율 JSON)]
```

아래 RAG와 GraphRAG는 기본 실행 경로에서 각각 독립적으로 실행해요. 두 패키지 사이의 분기·합류 또는 상호 호출은 없어요.

| 패키지 | 실행 DB | 역할 |
|---|---|---|
| `simple` | Oracle | 기본 RDB 기반 RAG |
| `simple_project` | Oracle | 실전 RDB 기반 RAG |
| `simple_graph` | Neo4j | 기본 독립 GraphRAG |
| `simple_project_graph` | Neo4j | 실전 독립 GraphRAG |

- Oracle RAG는 단순 벡터 검색에 그치지 않고 관계형 업무 모델, SQL JOIN, Oracle Vector Search, BM25·RRF 및 정형 데이터 조회를 활용해요.
- Neo4j GraphRAG는 Oracle 원본에서 변환·적재한 업무 그래프를 기반으로 검색, 관계 탐색, 근거 및 관세율 조회와 데이터 사용 정책 검증을 수행하도록 수행해요. 기본 실행 경로는 Neo4j만 사용해요.
- **관세율 저장 모델(M3):** 국가별 세부 품목 코드 노드에 관세율 상세 및 구성 요소를 JSON 속성으로 저장해요. HS 계층, 품목분류 결정, 규정, 문서·청크, 데이터 이용 정책 등 나머지 업무 데이터는 그래프 노드·관계 및 필요한 속성으로 구성해요. 관세율은 Cypher로 정확 조회하고 Python에서 기준일·유효기간·이용 정책 및 세율 조건을 검증해요.
- **Oracle 보조 조회(향후 확장, 미구현):** 세율 조건 기반 전체 품목 검색, 집계·통계 등 JSON 조회에 비효율적인 업무에 한해 선택적으로 SQL 조회 기능을 추가할 수 있어요. 기본 GraphRAG 실행 경로, Neo4j 장애 시 대체 경로 및 RAG·GraphRAG 비교 평가에는 사용하지 않아요.
- 네 패키지는 서로 직접 import하지 않아요. 정확한 정형 데이터 조회 및 정책 검증은 프로그램이 담당하고, LLM은 필요한 자연어 분석·해석·답변 생성에 활용해요.

실전판은 기존 LangGraph Multi-Agent, OpenAI LLM, NeMo Guardrails 및 Langfuse 구성을 유지해요.

### 처리 흐름 (실전판)

#### RDB 기반 RAG — Oracle 전용 (`simple_project`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Oracle RAG]
    C --> D[문서 검색 및 SQL 관계 조회]
    D --> E[Oracle 근거·관세율 조회]
    E --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

#### 독립 GraphRAG — Neo4j 기본, Oracle 보조 조회는 향후 선택 기능 (`simple_project_graph`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Neo4j GraphRAG]
    C --> D[시작점 검색 및 Cypher 관계 탐색]
    D --> E[Neo4j 근거 및 세번별 세율 JSON 조회]
    E --> P[Python 기준일·세율 조건 검증]
    C -.->|향후 선택 기능| Q[복잡한 세율 검색 및 집계]
    Q -.-> O[(Oracle SQL 보조 조회)]
    O -.-> P
    P --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

실선은 Neo4j만 사용하는 기본 실행 경로이며, 점선은 복잡한 정형 데이터 질의를 위한 향후 선택 기능(미구현)이에요. 점선 경로는 기본적으로 비활성화하며 Neo4j 장애 시 대체 경로나 비교 평가에 사용하지 않아요.

실전판의 대표 처리 흐름이에요. RAG와 GraphRAG는 별도 패키지로 실행되며, 질문에 따라 문서 검색·관계 탐색·관세율 조회를 생략할 수 있어요. 기존 안전성 검사와 검증 기준을 유지하며, 검증 실패 시 최대 한 번 복구를 시도하고 실패하면 답변을 보류해요. 관세율 표는 각 데이터베이스의 실제 조회 결과를 프로그램에서 구성하며 LLM이 세율을 임의로 생성하지 않아요.

## 데이터

모두 공공 자료이고, 답변에는 아래 자료만 써요. 원천마다 사용 가능 여부와 용도(SQL·검색·임베딩·그래프)를 판정해 두었고, 허용되지 않은 자료는 검색 후보에도 오르지 않아요.

| 자료 | 제공 | 이용 조건 | 쓰임 |
|---|---|---|---|
| HS부호, HS부호 단위별 품목명 | 관세청 | 공공누리 제1유형 (출처표시) | 품명 검색·표시 |
| 품목번호별 관세율표 (한국) | 관세청 | 공공누리 제1유형 | 관세율 SQL 조회 (2026년 적용분) |
| 관세청 품목분류 고시 (변경고시 제2026-55호 별표) | 관세청 | 저작권법 제7조 (국가의 고시) | 근거 검색·표시 (685건) |
| 관세법 별표 관세율표 (통칙·부·류의 주, 2022-12-31 개정) | 대한민국 | 저작권법 제7조 (법령) | 해석 규정 검색·근거 |
| 국가·지역별 표준코드 | 외교부 | 이용허락범위 제한 없음 | 국가·관세 영역 식별 |

- **보관 위치:** Oracle `TRADE_COMPLIANCE_ASSISTANT` 스키마의 `TCA_` 테이블과 Neo4j `TCA_` 그래프예요. 고시·규정 본문은 청크로 나눠 `text-embedding-3-small`로 임베딩했어요(887건).
- **보유 범위:** 관세율 425,049건(한국 380,216, 미국 32,251, 대만 12,582), HS·세부 품목 코드 60,720건이에요. 답변하는 관세율은 한국뿐이고, 미국·대만 관세율은 보관만 해요.
- **수입 요건:** 관세청 세관장확인대상물품(공공데이터포털)을 11,326개 번호 중 8,357개까지 모았어요. 남은 번호 수집과 Oracle 적재 확인은 남은 일이에요.
- **쓰지 않은 자료:** CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표는 이용 조건 문제로 쓰지 않아요.

출처·이용 조건·저작권 검토는 [데이터 출처와 수집 방법](src/trade_compliance_assistant/docs/01_프로젝트/데이터_출처_수집방법.md), 적재 순서는 [실행 가이드 3절](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md)에 있어요.

## 설치·실행

**필요한 것:** Python 3.12, [uv](https://docs.astral.sh/uv/), Oracle(Wallet 접속), Neo4j(그래프 두 패키지), OpenAI API 키. Langfuse 키는 실전판 추적에만 쓰고 없어도 실행돼요.

```bash
uv sync --locked
cp .env.example .env    # ORACLE_*, NEO4J_*, OPENAI_API_KEY, (선택) LANGFUSE_* 를 채워요
```

화면 실행 (패키지마다 하나씩):

```bash
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_project/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
```

명령행 실행과 시험:

```bash
uv run python -m trade_compliance_assistant.simple.main "330499 를 한국으로 수입하면 관세율은?"
uv run python -m trade_compliance_assistant.simple.main "질문" --search-only   # 답변 생성 없이 검색만
uv run pytest tests/trade_oracle -q                                           # DB·API 없이 도는 시험
TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle -q -k tca            # 실제 Oracle, 읽기 전용
```

- 질문 한 번마다 OpenAI API 요금이 들어요.
- `TRADE_RULE_NAVIGATION=0`이면 규정 단계 질문(이어서 답하기)이 꺼져요.
- 새 Oracle 환경을 처음 만들 때는 [Oracle 신규 환경 구축 절차](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_신규환경_구축절차.md)를 따라요.

자세한 명령은 [실행 가이드](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md)에 있어요.

## 디렉터리 구조

현재 저장소의 주요 디렉터리와 파일은 다음과 같아요.

```text
mle-02-p3-team2/
├── src/
│   ├── common/                                  # 공통 기능
│   └── trade_compliance_assistant/              # Oracle RAG·GraphRAG
│       ├── simple/
│       ├── simple_graph/
│       ├── simple_project/
│       ├── simple_project_graph/
│       ├── evaluation/
│       └── tools/data_pipeline/
├── tests/
│   ├── trade_oracle/
│   ├── test_common_background_loop.py
│   └── test_common_replay_terminal_logs.py
├── database/oracle/                             # Oracle DDL·운영 도구
├── docs/
│   ├── database/
│   ├── guides/
│   ├── reports/
│   └── INDEX.md
├── research/trade_compliance_assistant/
├── notebooks/
├── data/
├── logs/
├── .env.example
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

## 문서

팀 문서 목록은 [docs/INDEX.md](docs/INDEX.md) 에 있어요. 데이터 출처와 이용 조건은 [DATA_LICENSE.md](research/trade_compliance_assistant/DATA_LICENSE.md) 를 봐요.

## 환경설정 관리 방법

- `.env.example` 을 복사해 `.env` 를 만들고 값을 채워요.
- `.env` 와 API Key, 접속 정보, 비밀번호는 Git에 커밋하지 않아요.
- 환경변수를 추가하면 `.env.example` 에 이름만 함께 추가해요.
- `data/`, `logs/` 의 파일은 기본적으로 Git에서 제외돼요.

## 현재 상태

무역 업무의 네 패키지를 구현했어요. 그래프 두 패키지는 Neo4j `TCA_` 그래프를 써요.

## 평가 모듈

`src/trade_compliance_assistant/evaluation/` 은 검색·답변 구현과 독립적인 평가 전용 패키지예요.
네 업무 패키지의 실행 결과는 `tools/evaluate.py` 가 평가 입력으로 연결해요. 사용 방법은
[평가 모듈 README](src/trade_compliance_assistant/evaluation/README.md) 를 따라요.

## 디버깅

한 요청이 어떤 단계를 거쳤고 어디서 시간이 걸렸는지 세 곳에서 봐요.

- **화면 "자세히 보기":** 실전판(`simple_project`·`simple_project_graph`)은 실행 경로(Agent 순서·사용량), 검증 판정, Langfuse 링크를 보여 줘요. 단계별 진행 상자에는 네 패키지 모두 단계 이름과 단계마다 걸린 시간·결과가 쌓여요.
- **Langfuse 추적:** `.env`의 `LANGFUSE_*`를 채우면 실전판 요청이 단계별로 기록돼요. 질문·프롬프트·문서 원문은 보내지 않아요.
- **성능 로그:** `logs/trade_compliance_assistant/<패키지>/<날짜>/performance.log`에 요청마다 전체 시간, 모델 호출 수, Agent 순서가 JSON 한 줄로 남아요. 읽는 명령은 [선택식 분류 PC 테스트 11절](src/trade_compliance_assistant/docs/04_실행가이드/선택식_분류_PC_테스트.md)에 있어요.
- **명령행:** `--verbose`는 SQL 로그를 보여 주고, `--fact`로 사용자가 답한 사실을 붙여 화면의 한 차례를 다시 돌려 볼 수 있어요.

**디버깅 사례 (곰인형 손난로, 2026-12-22).** "전자레인지에 데워 쓰는 곰인형 손난로 수입 코드가 뭔가요?"를 실제 Oracle(읽기 전용)·OpenAI API로 돌렸어요.

| 단계 | 내용 |
|---|---|
| 찾은 문제 | 후보가 6307.90 / 9503.00 두 호로 갈렸는데 "어느 호에 더 가까운가요?"가 한 번도 나오지 않았어요(8번 실행). "자세히 보기"의 근거 등급 줄은 후보가 둘인데 등급 하나만 보였어요 |
| 원인 | "잘 모르겠음"으로 답한 사실 질문을 그 차례에만 기억해서, 다음 차례에 같은 뜻의 질문이 다시 나왔어요. 그래서 호 질문 차례가 오지 않았어요. 등급 줄은 후보 목록을 넘기지 않았어요 |
| 고친 것 | 모름으로 답한 질문을 대화가 끝날 때까지 기억하고, 같은 뜻의 질문은 코드가 걸러요. 등급 줄은 후보 번호마다 따로 보여 줘요. 네 패키지에 회귀 시험을 더했어요 |
| 고친 뒤 | 대화 7개 중 호가 둘로 갈린 3개에서 호 질문이 나왔고, 마무리 칸에 모른 사실과 사전심사 안내가 나왔어요. 같은 뜻의 질문이 한 번 다시 나와서 거르는 규칙을 더 고치고 회귀 시험에 넣었어요 |

전체 기록은 [실DB 점검 결과](src/trade_compliance_assistant/docs/05_평가/골든셋/실DB_점검_결과.md)에 있어요.

## 시연

질문 칸에서 "질문 종류"와 예시 질문(단계별 골든셋 v2 90건: 일반 36·Multi-hop 36·근거부족 18)을 고르거나, "직접 입력"으로 아래 질문을 써서 보내요. 시연용 시나리오 질문이면 사이드바에 "자동 답 (시연용)" 버튼이 나와요.

1. **한 번에 답하기:** "330499 를 한국으로 수입하면 관세율은?" → 2026년 한국 수입 세율이 나와요.
2. **이어서 좁히기:** "아기 그네는 어떤 HS 번호로 분류하나요?" → 류·사실 질문에 차례로 답하면(자동 답 1·2·3) 제9401호 쪽으로 좁혀지는지 봐요(정답 9401.71, 고시 연번 56).
3. **말 바꾸기:** "캡슐 커피머신을 수입할 때 HS 번호가 뭐예요?" → 가정용이라고 했다가 업소용으로 고쳐 답하고, 확인된 사실 목록에서 앞의 사실을 ✕로 지워요(정답 8419.81, 고시 연번 117).
4. **고시가 없는 물품:** "대나무로 만든 젓가락은 어떤 HS 번호로 분류하나요?" → 관세청 품목분류 고시 없이 규정 단계만으로 제4419호가 나오는지 봐요.
5. **모를 때:** 곰인형 손난로 질문에서 사실 질문에 "잘 모르겠음"으로 답하면, 호 질문을 거쳐 마무리 칸에 모른 사실과 사전심사 안내가 나와요.

시연 순서와 자동 답 버튼은 [종류별 질문 화면 테스트](src/trade_compliance_assistant/docs/04_실행가이드/종류별_질문_화면_테스트.md), 화면에서 볼 곳은 [선택식 분류 PC 테스트 12절](src/trade_compliance_assistant/docs/04_실행가이드/선택식_분류_PC_테스트.md)에 있어요.

## 회고·한계

**회고.**

- 처음에는 관세청 분류 사례를 찾아 번호를 고르는 방식이었어요. 공식 파일로 받을 수 있는 사례가 685건뿐이라 대부분의 물품은 사례가 없었고, 관세율표 규정으로 류 → 호를 좁히고 갈리는 곳에서 사실을 묻는 규정 중심으로 바꿨어요.
- 점수 대신 근거 배지를 붙였어요. 품목분류는 틀리면 추징·가산세가 붙는 일이라, "정확도 87%"보다 "어떤 근거로 골랐는지"를 보여 주는 편이 업무에 맞았어요.
- 같은 질문이어도 실행마다 후보와 다음 질문이 달라질 수 있어, 같은 질문 거르기와 모른 사실 기억은 모델에 맡기지 않고 코드로 정했어요.
- 자료마다 이용 조건을 먼저 확인했어요. 조건을 확인하지 못한 사례 자료(CLIP 등)는 빼고, 공식 고시·법령·공공데이터만 근거로 남겼어요.

**한계.**

- 관세율은 한국 수입분만 답하고, 거래별 적용 조건(용도·원산지)은 판정하지 않아요.
- "같은 물품인가"는 아직 LLM 판단이에요. 코드는 그 고시가 실제로 검색됐는지만 확인해요.
- 배지와 실제 정답률의 관계는 아직 재지 않았어요. 골든셋 v2(90문항)로 잴 계획이고, 재기 전까지는 배지를 정확도로 설명하지 않아요.
- RAGAS 평가는 평가 모듈에 연결만 했고(Faithfulness·Answer Relevancy), 골든셋으로 네 패키지를 돌린 결과는 아직 없어요.
- 그래프 두 패키지의 새 Neo4j 조회(10자리 세번, 호 아래 6자리)는 실제 그래프에서 아직 확인하지 않았어요.
- 수입 요건은 일부 번호만 모았어요.
