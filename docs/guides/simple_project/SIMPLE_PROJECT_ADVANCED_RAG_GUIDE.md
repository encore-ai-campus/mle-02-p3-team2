# Simple Project 고급 RAG 구현

기법은 **요청마다 하나를 골라** 쓴다 (`technique="rewrite" | "decompose" | "hyde" | "crag"`, 화면은 "고급 RAG 기법" 선택 상자). 고르지 않으면 기본 검색이다.

| 기법 | 개념 | 이럴 때 시도 | 추가 API 호출 |
|---|---|---|---|
| Query Rewriting | 사람의 말투를 검색에 맞는 표현으로 바꾼 뒤 검색 | 대화체 질문의 검색이 이상하다 | 1 |
| Query Decomposition | 여러 대상을 묻는 질문을 나눠 각각 검색하고 합침 | 비교 질문에서 한쪽이 빠진다 | 1 + 하위 질문당 임베딩 1 |
| HyDE | 답이 될 법한 가상 문서를 만들어 그 임베딩으로 검색 | 질문과 소개문의 표현이 전혀 다르다 | 1 |
| Corrective RAG | 답변 전에 검색 결과를 채점해 거르고, 모두 무관하면 한 번 재검색 | 무관한 게임이 근거에 섞이거나 없는 것을 묻는다 | 1, 재검색하면 약 5 |
| Self-RAG 응용 | 답변을 만든 뒤 스스로 검증하고 한 번만 다시 시도 | 항상 적용 | (기본 흐름에 포함) |

잘 되고 있으면 아무것도 쓰지 않는다. 호출과 시간만 늘어난다.

## 1. 구조

`AdvancedSearchService` 는 `GameSearchService` 를 생성자로 받아 그 메서드를 다르게 부른다. 상속하지 않기 때문에 GraphRAG 검색 객체를 넣으면 GraphRAG 에서도 그대로 동작한다.

```python
search = GameSearchService(client, repository, game_ids)        # 또는 GameGraphSearchService
advanced = AdvancedSearchService(client, search)
advanced.run("decompose", question, search_only=False)
```

| 기법 | 메서드 | SearchService 를 부르는 방식 |
|---|---|---|
| Query Rewriting | `_with_rewrite` | `retrieve(question, search_query=바꾼 검색어)` |
| Query Decomposition | `_with_decomposition` | 질문마다 `candidates(...)` → RRF 결합 → `rerank(...)` |
| HyDE | `_with_hyde` | `retrieve(question, embedding_text=가상 문서)` |
| Corrective RAG | `_corrective` | `retrieve` → 채점 → 모두 무관하면 검색어를 바꿔 `retrieve` 한 번 더 |
| Self-RAG 응용 | `GameVerificationService.review` | 생성 후 검증, 재생성 또는 `research` 1회 |

## 2. 모든 기법에 공통인 동작

- 재순위화와 답변은 항상 **사용자의 원래 질문** 기준이다.
- 만든 검색어·하위 질문·가상 문서는 답변 근거에 넣지 않는다. 가상 문서는 결과에도 담지 않고 글자 수만 남긴다.
- LLM 호출이 실패하면 기본 검색으로 계속하고 `advanced.fallback` 에 표시한다.
- 질문 검사, 검색 자료 검사, 근거 검증, 답변 검사는 어떤 기법에서도 생략하지 않는다.

## 3. 원본 연구와의 차이

- **Corrective RAG** 는 축소판이다. 원본의 웹 검색, 문서 분해·재구성은 없고, 채점과 한 번의 재검색만 있다.
- **Self-RAG** 는 반성 토큰을 학습한 모델이 아니라, 생성 후 별도 호출로 검증하고 제한적으로 다시 시도하는 응용이다.
