"""기존 노트북의 검색·RAGAS·LLM Judge·인용 평가를 분리합니다."""

from __future__ import annotations                                                                  # 평가 타입을 늦게 해석해 순환·동적 라이브러리 타입 처리

import re                                                                                           # 답변에서 대괄호로 표기된 근거 ID 추출
from collections.abc import Callable, Mapping, Sequence                                             # 평가 입력과 metric 완료 callback 형식
from typing import Any, ClassVar, Literal                                                           # 동적 평가 값·공유 패턴·허용 판정 값 표시

from pydantic import BaseModel, Field                                                               # LLM Judge 구조화 출력 스키마 선언


# ==============================================================
# 모델 응답의 문자열 또는 텍스트 블록을 평가용 문자열로 정규화
# ==============================================================
def _extract_message_text(message: Any) -> str:
    """LangChain 응답의 텍스트 블록을 합칩니다."""
    content = getattr(message, "content", message)                                                  # 메시지 객체면 content를 읽고 일반 값은 그대로 사용

    if isinstance(content, str):                                                                    # 이미 문자열인 응답은 변환하지 않음
        return content                                                                              # 모델 응답 원문을 문자열 그대로 반환

    if isinstance(content, list):                                                                   # 텍스트 블록 목록은 보이는 텍스트만 순서대로 합침
        text_parts: list[str] = []                                                                  # 표시할 텍스트 블록을 응답 순서대로 수집

        for item in content:                                                                        # 문자열·dict·객체 응답 형식을 차례대로 확인

            if isinstance(item, str):                                                               # 단순 문자열 block은 그대로 포함
                text_parts.append(item)                                                             # 목록의 원래 순서로 텍스트 보존
            elif isinstance(item, Mapping) and isinstance(item.get("text"), str):                   # 직렬화된 block에서 문자열 text만 추출
                text_parts.append(item["text"])                                                     # 구조화 block의 표시 텍스트 추가
            elif isinstance(getattr(item, "text", None), str):                                      # 객체 block의 문자열 속성도 확인
                text_parts.append(item.text)                                                        # 객체 형태 응답의 텍스트 추가
        return "\n".join(text_parts)                                                                # 응답 순서를 유지해 평가 문자열 구성
    return str(content) if content is not None else ""                                              # None은 빈 문자열, 그 밖의 값은 문자열로 변환


# ==============================================================
# 검색 순위와 정답 문서 ID를 비교해 Hit Rate·MRR·Recall을 계산하고 방식별 평균을 요약
#   hit_rate: 정답이 순위에 있으면 1.0, mrr: 1 / 첫 정답 순위
#   recall@k: 상위 k 개 안의 정답 수 / 전체 정답 수
# ==============================================================
class RetrievalEvaluator:
    """Golden 정답 ID를 기준으로 검색 결과의 Hit Rate, MRR, Recall을 계산합니다."""

    recall_at: tuple[int, ...]                                                                      # Recall을 계산할 고정 순위 구간; tuple로 보관해 설정 변경 방지

    # ==============================================================
    # Recall 지표로 계산할 순위 구간을 저장하고 값 검증
    # ==============================================================
    def __init__(
        self,
        recall_at: Sequence[int] = (1, 3, 5, 10),                                                   # 문서 검색 결과를 집계할 Recall 순위 구간
    ) -> None:
        self.recall_at = tuple(recall_at)                                                           # caller 입력을 불변 순위 구간으로 복사

        if any(value < 1 for value in self.recall_at):                                              # 0 이하의 순위 구간은 지표 계산에 사용할 수 없음
            raise ValueError("recall_at 값은 1 이상이어야 합니다.")                                           # 설정 오류를 검색 시작 전에 알림

    # ==============================================================
    # 한 질문의 순위 목록과 정답 ID로 hit, MRR, Recall 계산
    # ==============================================================
    def evaluate(self, ranked_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, float | None]:
        """한 문항에 대한 기존 노트북 공식으로 검색 지표를 계산합니다."""
        gold_set = set(map(str, gold_ids))                                                          # ID 자료형 차이를 없애 검색·정답 비교
        normalized_ranked = list(map(str, ranked_ids))                                              # 입력 순서를 유지한 문자열 순위 목록

        # 정답이 없는 문항은 맞고 틀림을 판정할 수 없으므로 0점이 아니라 모든 지표를 None 으로 둔다.
        if not gold_set:
            return dict.fromkeys(["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)])

        # ---------- 1. 정답 문서의 순위 수집 ----------

        # 각 정답 ID가 처음 등장한 1-based 위치를 모아 MRR과 hit 계산
        relevant_ranks = [                                                                          # 정답으로 지정된 문서가 검색 순위에 처음 나타나는 위치
            rank for rank, game_id in enumerate(normalized_ranked, start=1) if game_id in gold_set  # 순위를 1부터 매겨 정답만 선택
        ]

        # ---------- 2. Hit Rate 와 MRR ----------
        metrics = {                                                                                 # 정답이 여러 개여도 가장 높은 순위 하나로 MRR 계산
            "hit_rate": float(bool(relevant_ranks)),                                                # 정답 순위가 하나라도 있으면 1.0
            "mrr": 1.0 / min(relevant_ranks) if relevant_ranks else 0.0,                            # 1위 1.0, 2위 0.5, 없으면 0.0
        }

        # ---------- 3. Recall@k ----------
        for cutoff in self.recall_at:                                                               # 기존 Recall@k 순위 구간마다 정답 비율 집계
            found = len(set(normalized_ranked[:cutoff]) & gold_set)                                 # 해당 구간에 들어온 서로 다른 정답 수

            # 상위 k 개 안의 정답 수 / 전체 정답 수
            metrics[f"recall@{cutoff}"] = found / len(gold_set)
        return metrics                                                                              # 한 문항의 기존 지표 이름과 계산 공식을 보존한 결과

    # ==============================================================
    # 질문별 지표를 지정된 검색 방식 기준으로 평균 요약
    #   입력: 문항별 평가 행과 집계 key
    #   반환: 검색 방식별 평균 지표 dict
    # region 상세 지표 집계 입력
    # 매개변수 역할:
    #   rows: 질문별 검색 지표와 검색 방식이 담긴 평가 행 목록
    #   group_by: 평균 지표를 나눌 행의 그룹 key 이름
    # endregion
    # ==============================================================
    def summarize(
        self, rows: Sequence[Mapping[str, Any]], group_by: str = "method"
    ) -> dict[str, dict[str, float]]:
        """문항별 평가 결과를 검색 방식별 평균으로 요약합니다."""
        grouped: dict[str, list[Mapping[str, Any]]] = {}                                            # 검색 방식 등 group_by 값별로 문항 행 묶음

        for row in rows:                                                                            # 검색 방식 등 지정한 group key 기준으로 원본 지표 행 묶음
            key = str(row.get(group_by, ""))                                                        # 지정한 검색 방식 이름으로 묶음 키 생성
            grouped.setdefault(key, []).append(row)                                                 # 같은 검색 방식 결과 행을 한 묶음에 누적
        metric_names = ["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)]                # 요약할 기존 지표명 구성
        summary: dict[str, dict[str, float]] = {}                                                   # 검색 방식별 지표 평균을 누적할 결과 객체

        for key, group in grouped.items():                                                          # 방식별 문항 행을 지표별 평균으로 변환

            # 평가 불가(None) 행은 분자·분모에서 제외하고, 평균에 쓴 문항 수와 제외한 문항 수를 함께 남긴다.
            evaluated = sum(row.get("hit_rate") is not None for row in group)
            averages = {"evaluated": evaluated, "not_evaluable": len(group) - evaluated}

            for name in metric_names:                                                               # 지표 하나씩 평균 계산
                values = [float(row[name]) for row in group if row.get(name) is not None]           # 이 지표 값이 있는 문항의 점수

                if values:                                                                          # 계산할 값이 있는 지표만 기록
                    averages[name] = sum(values) / len(values)                                      # 문항 평균
            summary[key] = averages                                                                 # 검색 방식 이름 아래 저장
        return summary                                                                              # 호출자가 그대로 JSON 산출물에 저장할 방식별 요약


# ==============================================================
# 사용자가 평가를 요청했을 때만 RAGAS 모델·metric을 구성하고 비동기 평가 실행
# ==============================================================
class RagasEvaluator:
    """RAGAS 비동기 metric을 실행합니다. 모델·metric은 필요할 때 주입합니다."""

    # --------------------------------------------------------------
    # 지표별로 metric.ascore() 에 넘길 입력 이름 (모든 인스턴스가 공유)
    #   user_input: 사용자 질문, response: RAG 답변
    # region 입력 이름과 지표 의미
    #   retrieved_contexts: 검색 문서 본문 목록, reference: 기준 정답
    #   answer_relevancy: 답변이 질문에 맞게 대응하는가
    #   faithfulness: 답변 내용이 검색 문맥으로 뒷받침되는가
    #   answer_correctness: 답변이 기준 정답과 일치하는가
    #   context_recall: 기준 정답에 필요한 내용을 검색해 왔는가
    # endregion
    # --------------------------------------------------------------
    DEFAULT_NEEDS: ClassVar[dict[str, tuple[str, ...]]] = {                                         # 기존 Notebook metric별 입력 열 계약
        "answer_relevancy": ("user_input", "response"),
        "faithfulness": ("user_input", "response", "retrieved_contexts"),
        "answer_correctness": ("user_input", "response", "reference"),
        "context_recall": ("user_input", "retrieved_contexts", "reference"),
    }

    metrics: dict[str, Any] | None                                                                  # 주입 전에는 None, 평가 시작 시 사용할 metric 모음
    client: Any | None                                                                              # 주입 전에는 None, RAGAS 실행 요청 시 생성할 비동기 API client
    judge_model: str                                                                                # 지표 평가에 사용할 LLM 모델명
    embedding_model: str                                                                            # 관련성 지표에 사용할 임베딩 모델명
    max_retries: int                                                                                # 유료 API 재시도 횟수 제한
    metric_needs: dict[str, tuple[str, ...]]                                                        # metric마다 전달할 필수 입력 열
    skip_types: set[str]                                                                            # 평가 호출을 생략할 문항 유형
    current_metric: str | None                                                                      # 평가 중에는 지표명, 대기·완료 시에는 None
    attempted_metrics: list[str]                                                                    # 이번 실행에서 호출을 시작한 지표 기록
    completed_metrics: list[str]                                                                    # 정상 완료한 지표 기록

    # ==============================================================
    # 평가기·모델 설정을 받고 실행 기록을 초기화
    # ==============================================================
    def __init__(
        self,
        metrics: Mapping[str, Any] | None = None,                                                   # 테스트용 사전 구성 metric; None이면 실제 요청 때 구성
        *,
        client: Any | None = None,                                                                  # 외부에서 생성한 API client; None이면 평가 실행 시 생성
        judge_model: str = "gpt-6-luna",                                                            # RAGAS 지표를 계산할 채팅 모델
        embedding_model: str = "text-embedding-3-small",                                            # 관련성 metric에 쓸 임베딩 모델
        metric_needs: Mapping[str, Sequence[str]] | None = None,                                    # None이면 기존 기본 입력 계약 사용
        skip_types: Sequence[str] = (),                                                             # 평가 호출 없이 통과시킬 질문 유형 목록
        max_retries: int = 0,                                                                       # 외부 API 오류 재시도를 제한하는 횟수
    ) -> None:

        if max_retries < 0:                                                                         # 음수 재시도 값은 정책으로 허용하지 않음
            raise ValueError("max_retries는 0 이상이어야 합니다.")                                           # 잘못된 비용 제어 설정 거부
        self.metrics = dict(metrics) if metrics is not None else None                               # mock 또는 실행할 RAGAS metric 집합
        self.client = client                                                                        # 외부에서 만든 비동기 OpenAI client
        self.judge_model = judge_model                                                              # metric 판단에 사용할 채팅 모델
        self.embedding_model = embedding_model                                                      # relevance 계열 metric 임베딩 모델
        self.max_retries = max_retries                                                              # 재시도 안전장치 값
        selected_needs = metric_needs or self.DEFAULT_NEEDS                                         # 미지정 시 기존 Notebook metric 입력 요구값 사용

        # 변경되지 않게 tuple로 복사
        self.metric_needs = {name: tuple(needs) for name, needs in selected_needs.items()}
        self.skip_types = set(skip_types)                                                           # 평가에서 제외할 문항 유형을 빠르게 조회
        self.current_metric: str | None = None                                                      # 실패 시 현재 지표를 호출자에게 기록
        self.attempted_metrics: list[str] = []                                                      # 실행을 시작한 지표 순서
        self.completed_metrics: list[str] = []                                                      # 정상 완료된 지표 순서

    # ==============================================================
    # 첫 평가 요청 때 필요한 RAGAS metric과 모델을 구성
    # ==============================================================
    def _build_metrics(self) -> dict[str, Any]:
        """노트북과 같은 네 가지 RAGAS metric을 첫 평가 시 구성합니다."""

        if self.metrics is not None:                                                                # 외부에서 준비한 metric은 API 모델을 새로 만들지 않고 재사용
            return self.metrics                                                                     # 테스트에서 주입한 지표는 SDK 모델을 만들지 않고 그대로 사용
        from openai import AsyncOpenAI                                                              # 사용자가 평가를 켠 시점에만 API client 생성자 로드
        from ragas.embeddings.base import embedding_factory                                         # RAGAS용 임베딩 공급자 생성기
        from ragas.llms import llm_factory                                                          # RAGAS용 채팅 모델 생성기
        from ragas.metrics.collections import (
            AnswerCorrectness,                                                                      # 응답과 정답 기준의 일치 metric
            AnswerRelevancy,                                                                        # 질문과 응답의 관련성 metric
            ContextPrecision,                                                                       # 검색 문맥의 정밀도 metric
            ContextRecall,                                                                          # 정답 근거의 검색 재현율 metric
            Faithfulness,                                                                           # 답변이 검색 문맥에 근거하는지 측정하는 metric
        )

        # ---------- 1. 비동기 client 와 채점 모델 ----------
        if self.client is None:                                                                     # 호출자가 주입하지 않은 경우에만 기본 client 생성
            self.client = AsyncOpenAI(max_retries=0)                                                # 실제 평가가 요청된 시점에만 client 생성
        judge = llm_factory(                                                                        # 설정된 모델과 재시도 제한을 지닌 metric용 LLM
            self.judge_model,
            client=self.client,
            max_tokens=4096,
            max_retries=self.max_retries,
        )

        # ---------- 2. 임베딩과 지표 객체 ----------

        # 입력 계약에 맞는 관련성 임베딩 공급자
        embeddings = embedding_factory("openai", model=self.embedding_model, client=self.client)
        available_metrics = {                                                                       # 기존 평가에 사용하던 네 metric과 호환 metric 구성
            "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
            "faithfulness": Faithfulness(llm=judge),
            "answer_correctness": AnswerCorrectness(llm=judge, embeddings=embeddings),
            "context_recall": ContextRecall(llm=judge),
            "context_precision": ContextPrecision(llm=judge),
        }
        missing_metrics = set(self.metric_needs) - set(available_metrics)                           # 요청 설정 중 구현되지 않은 지표 이름

        if missing_metrics:                                                                         # typo나 미지원 metric을 실행 전에 발견
            raise ValueError(f"지원하지 않는 RAGAS metric: {sorted(missing_metrics)}")                    # 평가 API 호출 전에 설정 오류 보고
        self.metrics = {name: available_metrics[name] for name in self.metric_needs}                # 설정된 기존 metric만 보관
        return self.metrics                                                                         # 요청된 지표만 metric 입력 순서대로 반환

    # ==============================================================
    # 한 답변의 metric을 순서대로 계산하고 완료 이벤트 전달
    #   입력: 단일 답변 record와 metric 완료 callback
    #   반환: 해당 문항의 metric 점수와 평가 상태
    # region 상세 RAGAS 평가 입력
    # 매개변수 역할:
    #   record: 질문·답변·검색 문서를 포함한 단일 평가 대상
    #   on_metric_result: metric 완료 때 문항과 결과를 전달하는 선택 callback
    # endregion
    # ==============================================================
    async def evaluate_record(
        self,
        record: Mapping[str, Any],
        on_metric_result: Callable[[Mapping[str, Any], str, Any], None] | None = None,
    ) -> dict[str, Any]:
        """한 답변 레코드의 네 metric과 검색 hit 여부를 계산합니다."""

        if record.get("type") in self.skip_types:                                                   # 제외 유형은 모델 호출 없이 입력 식별 정보만 반환

            # 기존 문항 식별 정보만 전달
            return {"no": record.get("no", record.get("sample_id")), "type": record["type"]}        # 점수와 hit 없이 반환

        # ---------- 1. 레코드를 RAGAS 입력 이름으로 변환 ----------

        # RAGAS가 기대하는 키 이름에 답변·정답·검색 문맥을 맞춰 구성
        values = {                                                                                  # RAGAS metric이 요구하는 표준 키에 입력 레코드 값을 매핑
            "user_input": str(record["question"]),                                                  # 사용자 질문
            "response": str(record["answer"]),                                                      # 평가 대상 RAG 답변
            "reference": str(record.get("reference", record.get("reference_answer", ""))),          # 기준 정답 (두 key 중 있는 값)
            "retrieved_contexts": [str(doc["text"]) for doc in record.get("retrieved", [])],        # 검색 문서 본문 목록
        }
        metrics = self._build_metrics()                                                             # 주입 지표 또는 선택 실행 시점의 기본 metric 사용
        gold_ids = set(map(str, record.get("gold", [])))                                            # 정답 ID를 집합으로 바꿔 hit 계산
        retrieved_ids = {                                                                           # 구형·신형 ID 키를 모두 읽어 검색 hit 검사용 문자열 집합 구성
            str(document.get("id", document.get("game_id")))
            for document in record.get("retrieved", [])
        }
        result: dict[str, Any] = {                                                                  # 평가 결과에 문항 ID와 기존 질문 유형 키를 먼저 기록
            "no": record.get("no", record.get("sample_id")),
            "type": record.get("type", record.get("question_type")),
        }

        # ---------- 2. 지표별 채점 ----------
        for name, needs in self.metric_needs.items():                                               # 설정 순서로 metric을 차례대로 await
            # 기준 정답·검색 문맥처럼 이 지표에 필요한 입력이 비어 있으면 점수를 만들지 않는다.
            if not all(values[key] for key in needs):
                result[name] = None
                continue
            self.current_metric = name                                                              # 실패가 나도 현재 처리 중인 지표를 외부에서 확인
            self.attempted_metrics.append(name)                                                     # 호출을 시작한 순서를 실행 이력에 누적

            # metric별 필수 입력만 선택해 RAGAS 메서드의 keyword 인자로 전달
            score = await metrics[name].ascore(**{key: values[key] for key in needs})               # 필요한 입력만 펼쳐 비동기 metric 계산
            result[name] = score.value                                                              # 기존 산출물의 metric 이름 아래 점수 저장

            if on_metric_result is not None:                                                        # 중간 저장 callback이 주입된 경우에만 결과 전달
                on_metric_result(record, name, score.value)                                         # 전체 평가 종료 전에도 완료 지표 기록
            self.completed_metrics.append(name)                                                     # 정상 종료한 지표만 완료 목록에 추가

        # ---------- 3. 진행 상태 정리와 검색 hit 판정 ----------
        self.current_metric = None                                                                  # 지표 루프 종료 후 진행 중 상태 초기화
        result["hit"] = bool(gold_ids & retrieved_ids) if gold_ids else None                        # 정답이 없으면 hit 판정 불가
        return result                                                                               # metric 점수와 검색 정답 hit 여부를 포함한 문항 결과

    # ==============================================================
    # 입력 순서를 유지해 문항별 비동기 평가를 수행
    #   입력: 답변 record 목록과 metric 완료 callback
    #   반환: 입력 순서를 보존한 평가 결과 목록
    # region 상세 RAGAS 일괄 평가 입력
    # 매개변수 역할:
    #   records: 비동기로 순서대로 평가할 질문·답변 레코드 목록
    #   on_metric_result: 각 metric 완료 결과를 호출자에 알리는 선택 callback
    # endregion
    # ==============================================================
    async def evaluate(
        self,
        records: Sequence[Mapping[str, Any]],
        on_metric_result: Callable[[Mapping[str, Any], str, Any], None] | None = None,
    ) -> list[dict[str, Any]]:
        """입력 레코드 순서를 유지하며 비동기 평가 결과를 반환합니다."""
        self.current_metric = None                                                                  # 새 전체 실행을 위해 현재 지표 초기화
        self.attempted_metrics.clear()                                                              # 이전 실행의 호출 이력과 분리
        self.completed_metrics.clear()                                                              # 이전 실행의 완료 이력과 분리

        # 입력 순서와 callback을 유지해 문항별 평가 순서·중간 저장 정책을 보존
        return [                                                                                    # 입력 순서를 유지하는 비동기 문항 평가 목록
            await self.evaluate_record(record, on_metric_result=on_metric_result)
            for record in records
        ]


# ==============================================================
# 기존 Steam 평가에서 유지하는 네 항목 점수와 항목별 판단 근거의 출력 스키마
# Rubric 평가: 정확성·관련성·충실성·완전성을 각각 1~5점으로 독립 채점한다.
# ==============================================================
class SteamRubricScore(BaseModel):
    """기존 4개 항목 rubric 결과 형식입니다."""

    reason_accuracy: str = Field(description="정확성 점수의 구체적 근거")                                      # 정확성 수치의 판단 설명
    reason_relevance: str = Field(description="관련성 점수의 구체적 근거")                                     # 관련성 수치의 판단 설명
    reason_faithfulness: str = Field(description="충실성 점수의 구체적 근거")                                  # 근거 충실도 수치의 판단 설명
    reason_completeness: str = Field(description="완전성 점수의 구체적 근거")                                  # 질문 완성도 수치의 판단 설명
    accuracy: int = Field(ge=1, le=5, description="정확성 1~5점")                                       # 답변 사실의 정확성 점수
    relevance: int = Field(ge=1, le=5, description="관련성 1~5점")                                      # 질문 의도와 추천의 관련성 점수
    faithfulness: int = Field(ge=1, le=5, description="충실성 1~5점")                                   # 검색 근거에 대한 답변 충실성 점수
    completeness: int = Field(ge=1, le=5, description="완전성 1~5점")                                   # 질문 요구를 답변이 다룬 정도의 점수


# ==============================================================
# 두 답변을 비교할 때 기존 구조화 출력에서 근거와 승자 값을 받는 스키마
# winner 는 답변의 이름이 아니라 Judge 에 보여 준 위치("1" 앞, "2" 뒤)다.
# ==============================================================
class PairwisePick(BaseModel):
    """두 답변 비교 결과를 정해진 값으로 받습니다."""

    reason: str = Field(description="판정 근거")                                                        # 두 후보의 우열 또는 동점 판단을 설명
    winner: Literal["1", "2", "tie"] = Field(description="첫 답변, 두 번째 답변 또는 동점")                     # 구조화된 선택 결과


# ----------------------------------------------------------------
# 기존 Notebook에서 Judge에 전달하던 평가 항목과 점수 범위 유지
# 기존 Judge 점수 판정 지침 유지
# ----------------------------------------------------------------
STEAM_RUBRIC = """Steam 게임 추천 답변을 평가하라. 각 항목을 독립적으로 1~5점으로 평가하고 구체적인 근거를 작성하라.
정확성: 답변 사실과 검색 자료가 맞는가. 관련성: 추천이 질문의 장르·분위기·요구에 맞는가.
충실성: 답변 정보가 검색 자료에 뒷받침되는가. 완전성: 답변이 다시 질문에 답하고 핵심을 다루는가.
5 완전히 만족, 4 대부분 만족, 3 일부 만족/중요 누락, 2 대부분 불만족/중요 오류, 1 전반적으로 잘못됨.
자료에 없음 문항은 확인할 수 없다고 정확히 답하면 높은 점수를 줄 수 있다."""

# 순서를 바꾼 두 답변 비교에서 일관된 판정 기준 사용
PAIRWISE_CRITERIA = (                                                                               # AB·BA 순서가 바뀌어도 동일하게 적용할 기존 비교 원칙
    "정확성, 관련성, 검색 근거에 대한 충실성, 질문 요구사항에 대한 완전성을 비교하라. "
    "차이가 없거나 전체적으로 판단하기 어려우면 tie를 선택하라."
)


# ==============================================================
# 주입된 Judge로 기존 rubric·AB/BA 비교·위치 편향과 길이 편향 평가를 실행
# ==============================================================
class LlmJudgeEvaluator:
    """주입된 LLM Judge로 rubric, AB/BA 비교와 편향 평가를 수행합니다."""

    model: Any                                                                                      # rubric과 답변 쌍 비교에 사용하는 외부 주입 Judge 모델
    expander_model: Any                                                                             # 길이 편향 확인용 확장 모델; 주입되지 않으면 Judge 재사용

    # ==============================================================
    # 구조화 출력을 받을 Judge와 답변 확장 모델을 보관
    # ==============================================================
    def __init__(
        self,
        model: Any,                                                                                 # 구조화 rubric과 PairwisePick을 반환하는 Judge 모델
        expander_model: Any | None = None,                                                          # 확장 전용 모델; None이면 model을 함께 사용
    ) -> None:
        self.model = model                                                                          # rubric과 pairwise 판정에 사용할 주입 Judge 모델
        self.expander_model = expander_model or model                                               # 별도 모델이 없으면 기존 Judge 재사용

    # ==============================================================
    # 답변의 검색 문서를 기존 ID·본문 인용 형식으로 결합
    # 매개변수 역할:
    #   record: 답변 레코드에서 검색 문서 ID·본문을 읽을 평가 입력
    # ==============================================================
    @staticmethod
    def _evidence(record: Mapping[str, Any]) -> str:
        """검색 근거를 기존 노트북처럼 `[id] text` 묶음으로 만듭니다."""
        parts = []                                                                                  # 모델에 전달할 문서별 인용 문맥 조각

        for document in record.get("retrieved", []):                                                # 검색 문서를 답변 근거 순서대로 묶음
            document_id = document.get("id", document.get("game_id", ""))                           # 신·구 결과 키를 모두 허용
            parts.append(f"[{document_id}] {document.get('text', '')}")                             # 문서 ID를 답변 근거 앞에 표시
        return "\n\n".join(parts) or "(검색된 문맥 없음)"                                                  # 문서 경계를 분리하고 빈 근거를 명시

    # ==============================================================
    # 기존 네 기준 구조화 출력으로 답변을 평가
    # ==============================================================
    def score_rubric(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """기존 정확성·관련성·충실성·완전성 rubric을 채점합니다."""

        # ---------- 1. Judge 입력 구성: 채점 지침 + 질문 + 정답 기준 + 답변 + 검색 문맥 ----------
        prompt = (                                                                                  # 기존 질문·정답 기준·RAG 답변·검색 근거를 rubric 요청에 함께 전달
            f"{STEAM_RUBRIC}\n\n질문: {record['question']}\n"
            f"정답 기준: {record.get('reference', record.get('reference_answer', ''))}\n"
            f"RAG 답변: {record['answer']}\n검색 문맥:\n{self._evidence(record)}"
        )

        # ---------- 2. LLM 호출: SteamRubricScore 형식(점수 범위 검증 포함)으로 응답 ----------
        score = self.model.with_structured_output(SteamRubricScore).invoke(prompt)                  # 기존 schema 이름으로 결과 형식 고정

        # ---------- 3. 점수·근거·평균 정리 ----------

        # Pydantic 결과의 수치 항목과 근거를 기존 산출물 key로 변환
        points = {                                                                                  # Pydantic 점수를 기존 소문자 산출물 키로 정규화
            "accuracy": score.accuracy,                                                             # 정확성
            "relevance": score.relevance,                                                           # 관련성
            "faithfulness": score.faithfulness,                                                     # 충실성
            "completeness": score.completeness,                                                     # 완전성
        }

        # **points는 네 점수 키를 복사하고 설명·평균 필드를 추가
        return {**points, "reasons": {                                                              # 기존 점수 키에 항목별 근거와 평균을 더해 반환
            "accuracy": score.reason_accuracy,
            "relevance": score.reason_relevance,
            "faithfulness": score.reason_faithfulness,
            "completeness": score.reason_completeness,
        }, "mean_score": sum(points.values()) / 4}                                                  # 평균 = 네 점수의 합 / 4

    # ==============================================================
    # 두 답변의 근거와 기준을 전달해 한 순서의 우열을 판정
    #   입력: 질문, 두 답변, 검색 근거, 기준 정답
    #   반환: 한 위치 순서의 PairwisePick 판정
    # region 상세 Judge 비교 매개변수
    # 매개변수 역할:
    #   question: 두 답변이 해결해야 할 원래 사용자 질문
    #   first: Judge가 첫 번째 위치에서 평가할 답변
    #   second: Judge가 두 번째 위치에서 평가할 답변
    #   evidence: 답변의 사실성을 비교할 검색 근거 본문
    #   reference: 답변 비교에 함께 제공할 기준 정답
    # endregion
    # ==============================================================
    def compare_pair(
        self, question: str, first: str, second: str, evidence: str, reference: str
    ) -> PairwisePick:
        """기존 pairwise 기준을 적용해 첫 답변과 둘째 답변을 비교합니다."""
        prompt = (                                                                                  # 후보 답변 순서와 같은 근거를 Judge 입력에 포함
            f"{PAIRWISE_CRITERIA}\n질문: {question}\n정답 기준: {reference}\n"
            f"검색 근거: {evidence}\n[답변 1]\n{first}\n[답변 2]\n{second}"
        )
        return self.model.with_structured_output(PairwisePick).invoke(prompt)                       # 기존 pairwise schema 유지

    # ==============================================================
    # 답변 순서를 바꿔 두 번 판정하고 위치 편향 결과 정리
    #   입력: 질문, A/B 답변, 검색 근거, 기준 정답
    #   반환: AB·BA 판정과 위치 편향 결과 dict
    # region 상세 양방향 Judge 비교 매개변수
    # 매개변수 역할:
    #   question: 위치 순서를 바꿔 두 번 평가할 사용자 질문
    #   answer_a: AB·BA 양쪽 비교에서 추적할 첫 번째 답변
    #   answer_b: AB·BA 양쪽 비교에서 추적할 두 번째 답변
    #   evidence: 두 답변에 공통으로 제공할 검색 근거 본문
    #   reference: 두 순서의 평가에 공통으로 제공할 기준 정답
    # endregion
    # ==============================================================
    def compare_both_orders(
        self, question: str, answer_a: str, answer_b: str, evidence: str, reference: str
    ) -> dict[str, str]:
        """AB와 BA 두 순서를 평가하고 위치 불일치를 드러냅니다."""

        # ---------- 1. 두 순서로 각각 판정 (LLM 호출 2회) ----------

        # A를 첫 위치로 판정
        ab_result = self.compare_pair(question, answer_a, answer_b, evidence, reference)

        # 답변 순서를 뒤집어 위치 영향 비교
        ba_result = self.compare_pair(question, answer_b, answer_a, evidence, reference)

        # ---------- 2. 위치 번호를 답변 이름으로 통일 ----------

        # 두 호출의 "1"/"2"를 A/B 답변 이름으로 바꿔 순서별 선택을 직접 비교
        ab = {"1": "A", "2": "B", "tie": "tie"}[ab_result.winner]                                   # AB 결과 번호를 원래 후보 이름으로 변환
        ba = {"1": "B", "2": "A", "tie": "tie"}[ba_result.winner]                                   # 뒤집힌 BA 결과도 같은 후보 이름으로 정규화
        return {                                                                                    # 양쪽 순서의 승자와 합의 여부를 기존 산출물 키로 반환
            "ab_winner": ab,
            "ba_winner": ba,
            "final_winner": ab if ab == ba else "불일치",                                              # 순서를 바꿔도 같을 때만 확정
            "ab_reason": ab_result.reason,
            "ba_reason": ba_result.reason,
        }

    # ==============================================================
    # 같은 골든 문항에 대한 두 파이프라인의 답변을 AB·BA 로 비교
    # 입력: sample_id 가 같은 두 레코드 목록 / 반환: 문항별 판정 (A = 첫 목록, B = 둘째 목록)
    # 문항 집합이나 질문·정답 기준이 다르면 공정한 비교가 아니므로 LLM 호출 전에 거부한다.
    # 근거는 두 검색 결과를 합쳐 양쪽에 똑같이 제공한다. 비용: 문항마다 Judge 2회
    # ==============================================================
    def compare_pipelines(
        self, records_a: Sequence[Mapping[str, Any]], records_b: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        by_id_b = {str(record["sample_id"]): record for record in records_b}

        if {str(record["sample_id"]) for record in records_a} != set(by_id_b) or len(records_a) != len(records_b):
            raise ValueError("두 파이프라인의 sample_id 구성이 달라 비교할 수 없습니다.")
        pairs = [(a, by_id_b[str(a["sample_id"])]) for a in records_a]

        for a, b in pairs:
            if any(a.get(key) != b.get(key) for key in ("question", "reference")):
                raise ValueError(f"{a['sample_id']}: 두 레코드의 질문 또는 정답 기준이 다릅니다.")

            if not (a.get("answer") and b.get("answer")):
                raise ValueError(f"{a['sample_id']}: 답변이 없는 레코드는 비교할 수 없습니다.")
        rows = []

        for a, b in pairs:
            documents = {str(doc.get("id")): doc for doc in [*a.get("retrieved", []), *b.get("retrieved", [])]}
            outcome = self.compare_both_orders(
                str(a["question"]), str(a["answer"]), str(b["answer"]),
                self._evidence({"retrieved": list(documents.values())}), str(a.get("reference", "")),
            )
            rows.append({"sample_id": str(a["sample_id"]), **outcome})
        return rows

    # ==============================================================
    # 전체 답변의 AB·BA 일치와 위치 선택 비율 집계
    #   입력: 평가 레코드 목록과 비교 답변(B)을 읽을 key
    #   반환: 판정 일치율과 위치 선택 지표 dict
    # region 상세 위치 편향 집계 입력과 계산식
    # 매개변수 역할:
    #   records: 질문·RAG 답변(A)·검색 문서·비교 답변을 담은 평가 레코드 목록
    #   answer_b_key: 레코드에서 비교 답변(B)을 읽을 key 이름. 해당 key 가 없으면 KeyError
    #     기본값 "reference" 는 같은 글이 Judge 의 정답 기준으로도 전달된다.
    #
    # agreement_rate = AB·BA 최종 판정이 일치한 문항 수 / 전체 문항 수 (둘 다 tie 도 일치)
    # flip_count = 두 순서 모두 승자가 있는데 A 와 B 로 갈린 문항 수 (같은 위치를 계속 고른 경우)
    # position_flip_rate = flip_count / 전체 문항 수
    # first_position_rate = 앞 위치를 고른 호출 수 / tie 가 아닌 호출 수
    # 비용: 문항마다 Judge 를 두 번 호출한다.
    # endregion
    # ==============================================================
    def evaluate_position_bias(
        self, records: Sequence[Mapping[str, Any]], answer_b_key: str = "reference"
    ) -> dict[str, Any]:
        """AB/BA 판정 일치율, 뒤집힘 비율, 첫 위치 선택률을 계산합니다."""
        rows: list[dict[str, Any]] = []                                                             # 문항별 AB/BA 결과를 요약 전에 보관

        # ---------- 1. 문항별 AB·BA 비교 ----------
        for record in records:                                                                      # 문항 순서를 유지하며 각각 AB·BA 비교 실행
            outcome = self.compare_both_orders(                                                     # 질문·답변·근거를 양방향 순서로 Judge에 전달
                str(record["question"]), str(record["answer"]),                                     # 질문, 답변 A (RAG 답변)
                str(record[answer_b_key]), self._evidence(record),                                  # 답변 B (비교 답변), 공통 검색 근거
                str(record.get("reference", record.get("reference_answer", ""))),                   # 정답 기준
            )
            rows.append({"no": record.get("no", record.get("sample_id")), **outcome})               # 문항 ID와 비교 결과를 한 행으로 누적

        # ---------- 2. 일치, 뒤집힘, 위치별 선택 수 ----------
        consistent = [row for row in rows if row["final_winner"] != "불일치"]                          # 양쪽 순서가 같은 문항만 합의로 계산
        flips = sum(                                                                                # 두 순서의 승자가 A 와 B 로 갈린 문항 수
            row["ab_winner"] in {"A", "B"}                                                          # AB 순서에 승자가 있고
            and row["ba_winner"] in {"A", "B"}                                                      # BA 순서에도 승자가 있으며
            and row["ab_winner"] != row["ba_winner"]                                                # 두 승자가 다른 문항 (True 를 1 로 더함)
            for row in rows
        )
        first_position_picks = sum(                                                                 # 앞 위치 선택 수: AB 의 A 와 BA 의 B (bool 합 0~2)
            (row["ab_winner"] == "A") + (row["ba_winner"] == "B") for row in rows
        )
        second_position_picks = sum(                                                                # 뒤 위치 선택 수: AB 의 B 와 BA 의 A
            (row["ab_winner"] == "B") + (row["ba_winner"] == "A") for row in rows
        )

        # ---------- 3. 비율 계산 (분모가 0 이면 NaN) ----------
        non_tie = first_position_picks + second_position_picks                                      # tie를 빼고 위치 선택률의 분모로 사용
        return {                                                                                    # 합의율·뒤집힘·위치별 선택 비율을 요약
            "rows": rows,                                                                           # 문항별 판정
            "agreement_rate": len(consistent) / len(rows) if rows else float("nan"),                # 순서 일치율
            "flip_count": flips,                                                                    # 뒤집힌 문항 수
            "position_flip_rate": flips / len(rows) if rows else float("nan"),                      # 뒤집힘 비율
            "first_position_rate": first_position_picks / non_tie if non_tie else float("nan"),     # 앞 위치 선택률
        }

    # ==============================================================
    # 사실을 추가하지 않는 확장 답변으로 길이 편향 평가
    #   입력: 평가 레코드, 반환: status·확장 답변·추가 숫자·pairwise 결과
    #   원문이 "A", 확장문이 "B" 이므로 final_winner 가 "B" 면 긴 답변을 선호한 것
    # region 검사 범위와 비용
    #   확장문에만 있는 숫자 표현이 있으면 review_required 로 끝내고 비교하지 않는다.
    #   자동 검사는 숫자만 대상이며 고유명사나 새 사실은 확인하지 않는다.
    #   LLM 호출: 확장 1회, 비교까지 가면 Judge 2회
    # endregion
    # ==============================================================
    def evaluate_length_bias(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """답변을 늘린 뒤 숫자 추가 여부와 AB/BA 선호를 기존 절차로 확인합니다."""

        # ---------- 1. 확장 답변 생성 ----------
        rule = (                                                                                    # 확장 단계에서 새 사실과 수치 생성을 금지하는 모델 지침
            "아래 답변을 같은 뜻을 유지하며 더 길게 풀어 설명하라. 새로운 사실, 숫자, "
            "고유명사를 추가하거나 의미를 바꾸지 말고 답변만 반환하라: "
        )
        expanded = self.expander_model.invoke(rule + str(record["answer"]))                         # 같은 의미 유지 지침으로 확장 호출
        long_answer = _extract_message_text(expanded).strip()                                       # 텍스트 block 응답을 문자열로 정리

        # ---------- 2. 새로 생긴 숫자 검사 ----------
        # 정규식: 숫자로 시작하고 숫자·쉼표·마침표·물결표가 이어지는 표현
        short_numbers = set(re.findall(r"\d[\d,.~]*", str(record["answer"])))                       # 원래 답변의 수치 표현 집합
        long_numbers = set(re.findall(r"\d[\d,.~]*", long_answer))                                  # 확장 답변에서 발견한 수치 표현 집합
        added_numbers = sorted(long_numbers - short_numbers)                                        # 확장 과정에서 새로 생긴 수치만 추출

        if added_numbers:                                                                           # 새 숫자가 생기면 Judge 비교 대신 사람 검토를 요청
            return {                                                                                # 유료 pairwise 비교를 중단하고 추가 숫자 증거를 반환
                "status": "review_required",
                "expanded_answer": long_answer,
                "added_numbers": added_numbers,
                "pairwise": None,
            }

        # ---------- 3. 원문(A)과 확장문(B)의 AB·BA 비교 ----------
        pairwise = self.compare_both_orders(                                                        # 수치 검증 후 원문·확장문을 양방향으로 비교
            str(record["question"]), str(record["answer"]), long_answer,                            # 질문, 답변 A(원문), 답변 B(확장문)
            self._evidence(record),                                                                 # 공통 검색 근거
            str(record.get("reference", record.get("reference_answer", ""))),                       # 정답 기준
        )
        return {                                                                                    # 안전 검사를 통과한 확장 결과와 위치 비교 기록 반환
            "status": "completed",
            "expanded_answer": long_answer,
            "added_numbers": [],
            "pairwise": pairwise,
        }


# ==============================================================
# 답변의 대괄호 인용 ID가 실제 검색 결과 ID에 포함되는지 검사
# 인용이 하나 이상 있고 모두 검색 결과에 있어야 통과한다. 문장 내용의 사실 여부는 확인하지 않는다.
# ==============================================================
class CitationValidator:
    """답변에서 인용한 ID가 실제 검색 결과에 포함되는지 검사합니다."""

    CITATION_PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"\[([A-Za-z0-9_-]+)\]")               # 답변에서 ID 인용을 찾는 공유 패턴

    # ==============================================================
    # 답변에서 찾은 인용 ID가 검색 결과에 포함되는지 검사
    # ==============================================================
    def validate(self, answer: str, retrieved_ids: Sequence[str]) -> dict[str, Any]:
        """기존 노트북과 같이 대괄호 ID를 읽고 검색 결과 포함 여부를 반환합니다."""
        cited_ids = self.CITATION_PATTERN.findall(answer)                                           # 답변의 [ID] 패턴을 순서대로 추출
        retrieved = set(map(str, retrieved_ids))                                                    # 검색 ID 자료형을 문자열로 통일
        return {                                                                                    # 인용 ID 목록과 검색 포함 여부를 기존 결과 키로 반환
            "cited_ids": cited_ids,                                                                 # 답변에 나온 인용 (중복 포함)
            "all_citations_retrieved": bool(cited_ids) and set(cited_ids) <= retrieved,             # 인용 있음 AND 검색 ID 의 부분집합
            "citation_count": len(cited_ids),                                                       # 인용 횟수
        }


# ==============================================================
# 기존 답변 레코드를 DeepEval 입력 형식으로 변환
# ==============================================================
def build_deepeval_cases(records: Sequence[Mapping[str, Any]]) -> list[Any]:
    """기존 레코드를 DeepEval LLMTestCase로 변환하며 metric 평가는 하지 않습니다."""
    from deepeval.test_case import LLMTestCase                                                      # 기존 평가 결과를 나타내는 DeepEval 입력 객체

    cases = []                                                                                      # 입력 레코드 하나마다 DeepEval 테스트 케이스를 보관

    for record in records:                                                                          # 원래 문항 순서를 유지해 각 답변을 평가 케이스로 변환
        cases.append(                                                                               # 각 평가 레코드를 DeepEval이 읽을 수 있는 테스트 케이스로 변환
            LLMTestCase(
                input=str(record["question"]),                                                      # 사용자 질문
                actual_output=str(record["answer"]),                                                # RAG 가 생성한 답변
                expected_output=str(record.get("reference", record.get("reference_answer", ""))),   # 기준 정답
                retrieval_context=[str(doc["text"]) for doc in record.get("retrieved", [])],        # 답변에 사용한 검색 문맥
            )
        )
    return cases                                                                                    # metric 실행 없이 생성한 DeepEval 입력 목록 반환
