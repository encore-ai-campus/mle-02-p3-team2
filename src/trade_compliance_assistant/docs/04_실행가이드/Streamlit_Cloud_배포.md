# Streamlit Community Cloud 배포

배포 대상은 `simple_project_graph` 하나예요. 다른 세 패키지는 비교용이라 배포하지 않아요.

## 설정

| 항목 | 값 |
|---|---|
| 저장소 · 브랜치 | `darkping1980/mle-02-p3-team2`(fork) · `main` |
| Main file path | `src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py` |
| Python | 3.12 |
| 의존성 파일 | `src/trade_compliance_assistant/simple_project_graph/view/requirements.txt` |

Cloud 는 진입점 폴더의 의존성 파일을 저장소 루트의 `uv.lock` 보다 먼저 써요
([공식 문서](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies)).

## Secrets

앱 설정의 Secrets 에 아래 이름만 넣어요. 값은 저장소에 커밋하지 않아요.

```toml
OPENAI_API_KEY = ""
NEO4J_URI = ""
NEO4J_USERNAME = ""
NEO4J_PASSWORD = ""
NEO4J_DATABASE = ""
LANGFUSE_TRACING_ENABLED = "false"
HYEMI_API_KEY = ""
HYEMI_BASE_URL = ""
HYEMI_MODEL = ""
```

Oracle, MLflow, Langfuse 키는 넣지 않아요. 답변은 로컬 LLM(`HYEMI_*`)으로 하고, 임베딩은 OpenAI 를 써요. `TRADE_SHOW_OPENAI` 는 넣지 않아요.

## 접속 제한

질문마다 임베딩 비용(OpenAI)이 들고 로컬 LLM 서버를 써요. 저장소가 공개라 앱도 기본이 공개이므로, 앱 설정 **Sharing** 에서
**Only specific people can view this app** 으로 바꾼 뒤 Secrets 를 넣어요.

## 의존성 선정

화면 진입점에서 실제로 import 하는 라이브러리만 적었어요.

| 구분 | 라이브러리 |
|---|---|
| 화면·표 | streamlit, pandas |
| 그래프 DB | neo4j, certifi |
| 모델·흐름 | openai, langchain, langchain-core, langchain-openai, langgraph, pydantic |
| 안전 검사 | nemoguardrails |
| 검색 | kiwipiepy, rank-bm25 |
| 서식 | pymupdf |
| 그 밖 | python-dotenv, langfuse(코드가 import 함, 추적은 끔) |

뺀 것: oracledb, psycopg, pgvector, supabase, sqlalchemy, langchain-postgres, rapidocr, winrt-*, openpyxl, pypdf,
aiosql, tiktoken 직접 선언, ragas, deepeval, mlflow, pytest. 일부는 위 라이브러리의 하위 의존성으로 설치될 수 있어요.

## 배포 화면에서 다른 점

- 답변 LLM 은 "Hyemi GPU Server"(로컬 LLM) 라디오 버튼 하나만 선택된 채 표시해요. RAGAS 채점 LLM 선택은 보이지 않아요. `HYEMI_*` 값이 없으면 OpenAI 로 넘어가지 않고 질문을 받지 않아요.
  `TRADE_SHOW_OPENAI=true` 를 넣으면 뒤에 OpenAI API 라디오 버튼이 붙어요.
- RAGAS 채점 버튼은 ragas 가 설치되지 않아 보이지 않아요. 평가 결과 화면은 저장된 JSON 만 읽어요.
- 공식 서식 원본은 저장소에 없어서 서식 초안은 안내 문구만 나와요.

## 등록 상태 (2026-12-26)

- 주소: https://mle-02-p3-team2-trade.streamlit.app/
- 등록 저장소: `darkping1980/mle-02-p3-team2`(팀 저장소의 fork) · `main`. 팀 조직은 배포 키가 꺼져 있어 직접 등록하지 못해요.
- 팀 `main` 이 바뀌면 `gh repo sync darkping1980/mle-02-p3-team2` 를 실행해야 앱에 반영돼요.
- Cloud 로그: 전용 `requirements.txt` 로 127개 설치.
- 배포 앱 확인(답변 LLM 은 로컬, 임베딩은 OpenAI): 질문 처리(32초), Neo4j 조회, 후보 트리, 번호 선택 결과(관세율·한미 FTA·수입 요건), 물품 설명, 이어 묻기, 평가 결과 화면, 서식 초안(원본 PDF 가 없으면 안내 문구).
- 미확인: 분류 근거·관세율 상세 팝업.
- Deploy Key: Streamlit 이 fork 에 자동 등록한 읽기 전용 키 1개. 앱이 코드를 가져오는 데 써요.
