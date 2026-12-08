"""검색·입력 검사 개선 루프가 공유하는 실행기: 후보 하나 생성(Codex) -> 재채점 -> 개선된 후보만 채택합니다."""

import difflib                                                                                                       # 후보 변경 내용을 diff 로 기록
import hashlib                                                                                                       # 보호 파일 변경 감지용 sha256
import json                                                                                                          # 점수·요약 JSON 입출력
import os                                                                                                            # 환경변수 복사
import shutil                                                                                                        # 작업 영역 임시 복사, codex 실행 파일 탐색
import subprocess                                                                                                    # Codex·채점기를 별도 프로세스로 실행
import sys                                                                                                           # 채점기를 같은 파이썬으로 실행
import tempfile                                                                                                      # Codex 가 일할 임시 폴더
import time                                                                                                          # 반복 시간 측정과 종료 시각 계산
from collections.abc import Callable                                                                                 # 채점·판정 함수 타입
from pathlib import Path                                                                                             # 파일 경로

from dotenv import load_dotenv                                                                                       # 프로젝트 환경 설정 읽기
from langfuse import Evaluation, Langfuse                                                                            # 데이터셋 실험과 문항별 점수 기록

from .config import CODEX_TIMEOUT_SECONDS, HIDDEN_SET_MARKERS, SCORE_TIMEOUT_SECONDS, SECRET_ENV_MARKERS             # 제한 시간·숨긴 세트·비밀 환경변수 표시


# ==============================================================
# 파일 내용의 sha256 해시(한 글자만 바뀌어도 달라지는 지문)를 반환
# 입력: 파일 경로 / 반환: 16진수 해시 문자열
# ==============================================================
def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()                                                             # 파일 전체를 바이트로 읽어 해시 문자열 계산


# ==============================================================
# 폴더 안 모든 파일의 상대 경로 -> 해시 (Codex 가 다른 파일을 만들거나 바꿨는지 비교용)
# 입력: 폴더 경로 / 반환: {"search_config.json": 해시, ...}
# ==============================================================
def folder_digests(folder: Path) -> dict[str, str]:

  # 딕셔너리 컴프리헨션: 하위 폴더까지(rglob) 훑어 파일만 골라 "상대 경로: 해시" 로 만든다.
    return {
        path.relative_to(folder).as_posix(): file_digest(path)                                                       # 키는 / 로 구분한 상대 경로
        for path in folder.rglob("*")                                                                                # 폴더 아래의 모든 항목
        if path.is_file()                                                                                            # 폴더는 제외
    }


# ==============================================================
# 채점기(evaluate.py)를 별도 프로세스로 실행해 점수 사전을 받음
# 입력: 채점기 파일, 후보 설정·규칙 파일, 세트 이름(tune 또는 holdout)
# 반환: 채점기가 출력한 JSON 사전 (모양이 틀린 후보는 CalledProcessError)
# region 별도 프로세스로 실행하는 이유
# 후보 파일은 Codex 가 쓴 내용이므로 이 프로세스 안에서 평가하지 않는다. -I 는 현재 폴더·사용자 설정을 import 경로에서 뺀다.
# 정규식이 오래 걸리는 후보도 제한 시간(SCORE_TIMEOUT_SECONDS)이 지나면 TimeoutExpired 로 끝나 후보만 버려진다.
# endregion
# ==============================================================
def score_with_subprocess(evaluate_file: Path, candidate_path: Path, split: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-I", str(evaluate_file), str(candidate_path), split],                                      # 채점기 경로, 후보 파일, 세트
        capture_output=True,                                                                                         # 표준출력·표준오류를 결과 객체에 담음
        text=True,                                                                                                   # 바이트가 아닌 문자열로 받음
        encoding="utf-8",                                                                                            # 채점기의 출력 인코딩
        timeout=SCORE_TIMEOUT_SECONDS,                                                                               # 넘으면 TimeoutExpired
        check=True,                                                                                                  # 종료 코드가 0 이 아니면 CalledProcessError
    )
    return json.loads(result.stdout)                                                                                 # 마지막 출력 줄이 점수 JSON


# ==============================================================
# Codex 에게 넘길 환경변수: API 키·DB 접속 정보가 이름에 든 항목을 뺀 복사본
# 입력: 없음 / 반환: 환경변수 사전
# ==============================================================
def make_codex_env() -> dict[str, str]:

  # 현재 프로세스 환경변수 중, 이름(대문자)에 비밀 표시 낱말이 하나도 없는 항목만 복사한다.
    return {
        key: value for key, value in os.environ.items()                                                              # 환경변수 이름과 값
        if not any(marker in key.upper() for marker in SECRET_ENV_MARKERS)                                           # any: 표시 낱말이 하나라도 있으면 True
    }


# ==============================================================
# 임시 작업 폴더에서 Codex 를 한 번 실행 (쓰기는 그 폴더 안으로만 허용)
# 입력: 작업 폴더, 프롬프트, 반복 기록 폴더, 제한 시간(초) / 반환: Codex 종료 코드
# region 실행 옵션
# -C: 작업 폴더, -s workspace-write: 그 폴더 밖 쓰기 금지, -a never: 허락을 묻지 않음 (비대화형)
# --json: 이벤트를 events.jsonl 에 기록, -o: 마지막 답변을 last.md 에 저장
# 프롬프트는 표준입력으로 전달한다. 로그인은 ChatGPT 계정을 쓰므로 API 키 환경변수는 넘기지 않는다.
# endregion
# ==============================================================
def run_codex(work_dir: Path, prompt: str, folder: Path, timeout: float) -> int:
    codex = shutil.which("codex.exe") or shutil.which("codex.cmd") or shutil.which("codex")                          # 설치된 Codex CLI 위치

    if codex is None:                                                                                                # 세 이름 모두 PATH 에 없음
        raise FileNotFoundError("codex 를 찾지 못했습니다 - 설치와 로그인을 확인하세요")

  # 표준출력(이벤트)과 표준오류를 반복 기록 폴더의 파일로 바로 받는다.
    with open(folder / "events.jsonl", "wb") as events, open(folder / "stderr.log", "wb") as errors:
        done = subprocess.run(
            [
                codex,                                                                                               # 실행 파일
                "-a", "never",                                                                                       # 승인을 묻지 않음
                "exec",                                                                                              # 비대화형 실행
                "-C", str(work_dir),                                                                                 # 작업 폴더 (임시 사본)
                "-s", "workspace-write",                                                                             # 쓰기는 작업 폴더 안만 허용
                "--skip-git-repo-check",                                                                             # 임시 폴더가 Git 저장소가 아니어도 실행
                "--json",                                                                                            # 이벤트를 JSON 줄로 출력
                "-o", str(folder / "last.md"),                                                                       # 마지막 답변 저장 위치
                "-"                                                                                                  # 프롬프트를 표준입력에서 읽음
            ],
            input=prompt.encode("utf-8"),                                                                            # 표준입력으로 보낼 지시문
            stdout=events,                                                                                           # 이벤트 기록 파일
            stderr=errors,                                                                                           # 오류 출력 파일
            env=make_codex_env(),                                                                                    # 비밀 항목을 뺀 환경변수
            timeout=timeout,                                                                                         # 넘으면 TimeoutExpired
        )
    return done.returncode                                                                                           # 0 이 아니면 호출자가 실패로 처리


# ==============================================================
# Codex 이벤트 기록에 숨긴 평가 세트 흔적이 몇 번 나오는지 셈
# 입력: events.jsonl 경로 / 반환: 흔적 횟수 (이름 없이 읽은 경우는 못 잡는 간이 확인)
# ==============================================================
def count_hidden_set_mentions(events_path: Path) -> int:

    if not events_path.exists():                                                                                     # Codex 가 기록을 남기지 못한 경우
        return 0
    text = events_path.read_text(encoding="utf-8", errors="replace").lower()                                         # 깨진 글자는 대체하고 소문자로 비교
    return sum(text.count(marker) for marker in HIDDEN_SET_MARKERS)                                                  # 표시 낱말별 등장 횟수의 합


# ==============================================================
# 기존 문항별 채점 결과와 반복 정보를 Langfuse 실험에 기록
# ==============================================================
def record_langfuse(
    loop_name: str,                                                                                                  # 루프 이름 (search, input_guard)
    iteration: int,                                                                                                  # 반복 번호 (0 은 기준선)
    report: dict,                                                                                                    # 채점 결과 (문항별 items 포함) 또는 error
    candidate: str,                                                                                                  # 이번 후보 파일 내용
    previous: str,                                                                                                   # 직전 최고 파일 내용
    accepted: bool,                                                                                                  # 후보 채택 여부
    seconds: float,                                                                                                  # 이번 반복에 걸린 시간
    metrics: dict,                                                                                                   # 집계 숫자 지표
    history: Path,                                                                                                   # 이번 실행의 기록 폴더
    prompt: str                                                                                                      # Codex 지시문
) -> None:

  # ---------- 1. 전송 조건 확인과 client 생성 ----------

    if report.get("split", "tune") != "tune":                                                                        # split 이 없는 오류 결과는 tune 으로 간주
        raise ValueError("숨긴 평가 세트는 개선 루프에 기록하지 않습니다")
    load_dotenv()                                                                                                    # 기존 프로젝트 설정 사용

    if not all(os.getenv(name) for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")):
        raise ValueError("Langfuse 접속 설정이 없습니다")
    client = Langfuse(timeout=10)                                                                                    # 설정된 서버에 요청할 SDK 클라이언트

  # ---------- 2. 골든셋 데이터셋 등록 ----------
    database = "postgresql" if "steam_game_recommender_postgresql" in __name__ else "oracle"                         # 실험을 기록할 DB 버전
    golden_path = Path(__file__).resolve().parents[4] / "notebooks" / "59-8-2_steam_golden_dataset.jsonl"            # 기존 골든셋 JSONL 경로
    golden_text = golden_path.read_text(encoding="utf-8")                                                            # 골든셋 원본 내용
    golden_name = "steam-golden-" + hashlib.sha256(golden_text.encode("utf-8")).hexdigest()[:12]                     # 내용 해시를 포함한 골든셋 이름
    client.create_dataset(name=golden_name, description="기존 Steam 골든셋")                                              # 서버에 데이터셋 등록

    for line in golden_text.splitlines():                                                                            # JSONL 한 줄 = 골든셋 문항 하나

        if line.strip():                                                                                             # 빈 줄 제외
            case = json.loads(line)                                                                                  # 문항 dict
            item_id = hashlib.sha256(f"{golden_name}:{case['sample_id']}".encode()).hexdigest()                      # 같은 문항은 항상 같은 ID (재실행해도 중복 없음)
            client.create_dataset_item(
                dataset_name=golden_name,                                                                            # 문항을 넣을 데이터셋
                id=item_id,                                                                                          # 고정 문항 ID
                input={"question": case["question"]},                                                                # 평가 입력: 질문
                expected_output={"answer": case["reference_answer"], "gold": case["gold"]},                          # 기대값: 기준 답변과 정답 게임
                metadata={"sample_id": case["sample_id"]}                                                            # 원본 문항 번호
            )

  # ---------- 3. 현재 루프의 튜닝 데이터셋 등록 ----------
    dataset_path = Path(__file__).parent / (
        "search" if loop_name.startswith("search") else "input_guard"                                                # 루프 이름으로 하위 폴더 선택
    ) / "controller" / "data" / "tune.jsonl"                                                                         # 현재 루프의 튜닝 문항 경로
    dataset_text = dataset_path.read_text(encoding="utf-8")                                                          # 튜닝 세트 원본 내용
    dataset_hash = hashlib.sha256(dataset_text.encode("utf-8")).hexdigest()[:12]                                     # 데이터셋 버전을 구분할 내용 해시
    dataset_name = f"steam-{database}-{loop_name}-tune-{dataset_hash}"                                               # DB 버전과 루프별 튜닝 데이터셋 이름
    client.create_dataset(name=dataset_name, description="Steam 개선 루프 튜닝 문항")                                        # 서버에 데이터셋 등록
    cases = [json.loads(line) for line in dataset_text.splitlines() if line.strip()]                                 # 튜닝 문항 목록

    for case in cases:                                                                                               # 문항마다 데이터셋 항목 등록
        item_id = hashlib.sha256(f"{dataset_name}:{case['id']}".encode()).hexdigest()                                # 데이터셋·문항 조합의 고정 ID
        client.create_dataset_item(
            dataset_name=dataset_name,                                                                               # 대상 데이터셋
            id=item_id,                                                                                              # 고정 문항 ID
            input=case,                                                                                              # 문항 전체를 입력으로 보관
            metadata={"case_id": case["id"]}                                                                         # 채점 결과와 연결할 문항 ID
        )

  # ---------- 4. Codex 지시문(Prompt) 버전 확인 ----------
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()                                                 # 실제 Codex 지시문 내용의 해시
    prompt_name = f"steam-{database}-{loop_name}-codex-{prompt_hash[:12]}"                                           # 지시문 내용별 프롬프트 이름

    try:
        saved_prompt = client.get_prompt(
            prompt_name,                                                                                             # 같은 내용의 지시문이 이미 등록됐는지 조회
            cache_ttl_seconds=0,                                                                                     # 캐시를 쓰지 않고 서버 값 확인
            max_retries=0                                                                                            # 재시도하지 않음
        )
    except Exception:                                                                                                # 없으면(조회 실패) 새로 등록
        saved_prompt = client.create_prompt(name=prompt_name, prompt=prompt)

  # ---------- 5. 실험 실행에 사용할 함수 준비 ----------
    by_id = {row["id"]: row for row in report.get("items", [])}                                                      # 문항 ID로 찾는 기존 평가 결과
    dataset = client.get_dataset(dataset_name)                                                                       # 등록된 튜닝 데이터셋 조회

  # ==============================================================
  # 데이터셋 문항 ID에 맞는 기존 평가 결과 반환
  # ==============================================================
    def task(*, item, **kwargs):                                                                                     # item: 데이터셋 문항. 검색·채점을 다시 하지 않는다
        return by_id.get(
            item.metadata["case_id"],                                                                                # 이 문항의 저장된 결과
            {"error": report.get("error", "결과 없음")}                                                                  # 결과가 없으면 오류 표시
        )

  # ==============================================================
  # 기존 문항별 결과를 Langfuse 점수 목록으로 변환
  # ==============================================================
    def evaluator(*, output, **kwargs):                                                                              # output: task 가 돌려준 문항 결과

        if "metrics" in output:                                                                                      # 검색 루프 결과: 지표 사전
            values = output.get("metrics", {})
        elif "blocked" in output:                                                                                    # 입력 검사 결과: 차단 여부
            values = {"blocked": output.get("blocked")}
        else:                                                                                                        # 오류 결과에는 점수 없음
            values = {}

        if "blocked" in output:                                                                                      # 공격 차단과 정상 오차단을 이름으로 구분
            values["attack_blocked" if output["kind"] == "attack" else "false_block"] = output["blocked"]

        return [
            Evaluation(name=name, value=value)                                                                       # 점수 하나
            for name, value in values.items()
            if isinstance(value, (int, float))                                                                       # 숫자(bool 포함)만 점수로 기록
        ]

  # ==============================================================
  # 기존 집계 결과와 채택 여부를 실험 점수로 변환
  # ==============================================================
    def run_evaluator(**kwargs):                                                                                     # 실험 전체에 붙일 점수 (인자는 쓰지 않음)
        values = {
            **metrics,                                                                                               # 루프의 집계 지표를 펼침
            "accepted": int(accepted),                                                                               # 채택 1, 버림 0
            "seconds": seconds                                                                                       # 반복 시간
        }
        return [Evaluation(name=name, value=value) for name, value in values.items()]


  # ---------- 6. 실험 기록 전송과 로컬 연결 정보 저장 ----------
    run_name = f"{history.name}-iter-{iteration:02d}"                                                                # 실행 시각과 반복 번호를 담은 실험 이름
    result = dataset.run_experiment(
        name=run_name,                                                                                               # 실험 이름
        task=task,                                                                                                   # 문항별 결과를 돌려주는 함수
        evaluators=[evaluator],                                                                                      # 문항 점수 함수 목록
        run_evaluators=[run_evaluator],                                                                              # 실험 집계 점수 함수 목록
        max_concurrency=1,                                                                                           # 문항을 하나씩 처리
        metadata={
            "database": database,                                                                                    # DB 버전
            "loop": loop_name,                                                                                       # 루프 이름
            "iteration": iteration,                                                                                  # 반복 번호
            "accepted": accepted,                                                                                    # 채택 여부
            "seconds": seconds,                                                                                      # 걸린 시간
            "metrics": metrics,                                                                                      # 집계 지표
            "candidate": candidate,                                                                                  # 설정 후(이번 후보)
            "previous": previous,                                                                                    # 설정 전(직전 최고)
            "prompt_name": prompt_name,                                                                              # 지시문 이름
            "prompt_version": saved_prompt.version,                                                                  # 지시문 버전
            "prompt_sha256": prompt_hash                                                                             # 지시문 내용 해시
        }
    )
    client.flush()                                                                                                   # 종료 전 비동기 기록 전송
    (history / f"{iteration:02d}" / "langfuse.json").write_text(                                                     # 반복 폴더에 서버 기록의 식별 정보 저장
        json.dumps({
            "experiment_id": result.experiment_id,                                                                   # Langfuse 실험 ID
            "dataset": dataset_name,                                                                                 # 튜닝 데이터셋 이름
            "prompt_version": saved_prompt.version                                                                   # 지시문 버전
        }),
        encoding="utf-8"
    )
    print("Langfuse 실험:", result.experiment_url)                                                                     # 화면에서 바로 열 수 있는 주소


# ==============================================================
# 반복 하나를 파일(candidate·scores·changes.diff)·summary.jsonl·Langfuse 실험 으로 기록
# 입력: 루프 이름, 반복 번호, 점수, 후보 글, 직전 최고 글, 채택 여부, 걸린 초, 반복 폴더, 요약 지표, 기록 폴더
# 반환: 없음 (콘솔에 한 줄 출력)
# ==============================================================
def record_iteration(
    loop_name: str,                                                                                                  # 루프 이름
    iteration: int,                                                                                                  # 반복 번호
    report: dict,                                                                                                    # 채점 결과 또는 error
    candidate: str,                                                                                                  # 이번 후보 내용
    previous: str,                                                                                                   # 직전 최고 내용
    accepted: bool,                                                                                                  # 채택 여부
    seconds: float,                                                                                                  # 걸린 시간(초)
    folder: Path,                                                                                                    # 이번 반복 폴더
    metrics: dict,                                                                                                   # 요약 지표 (실패한 후보는 빈 사전)
    history: Path,                                                                                                   # 이번 실행 폴더
    prompt: str                                                                                                      # Codex 지시문
) -> None:

  # ---------- 1. 후보와 점수를 반복 폴더에 저장 ----------
    (folder / "candidate.json").write_text(candidate, encoding="utf-8")                                              # 채점한 후보 원문
    (folder / "scores.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")          # 문항별 결과까지 포함한 점수

  # 직전 최고 설정과 이번 후보의 차이를 diff 로 남김 (바뀐 설정·규칙 확인용)
    diff = "".join(difflib.unified_diff(
        previous.splitlines(True),                                                                                   # 직전 최고의 줄 목록 (True: 줄바꿈 문자 유지)
        candidate.splitlines(True),                                                                                  # 이번 후보의 줄 목록
        "best-before",                                                                                               # diff 의 이전 쪽 이름
        "candidate"                                                                                                  # diff 의 이후 쪽 이름
    ))
    (folder / "changes.diff").write_text(diff, encoding="utf-8")                                                     # 같으면 빈 파일

  # ---------- 2. 실행 요약에 한 줄 추가 ----------
    line = {
        "iteration": iteration,                                                                                      # 반복 번호
        **metrics,                                                                                                   # 요약 지표를 펼쳐 넣음
        "accepted": accepted,                                                                                        # 채택 여부
        "seconds": round(seconds, 1)                                                                                 # 소수 첫째 자리까지
    }

    if "error" in report:                                                                                            # 모양이 틀린 후보의 실패 원인
        line["error"] = report["error"]

    with open(history / "summary.jsonl", "a", encoding="utf-8") as file:                                             # "a": 기존 줄 뒤에 추가
        file.write(json.dumps(line, ensure_ascii=False) + "\n")

  # ---------- 3. Langfuse 기록 (실패해도 루프는 계속) ----------

    try:
        record_langfuse(
            loop_name,
            iteration,
            report,
            candidate,
            previous,
            accepted,
            seconds,
            metrics,
            history,
            prompt
        )
    except Exception as error:                                                                                       # 접속 설정 누락·전송 오류를 모두 여기서 처리
        message = f"Langfuse 기록 실패: {type(error).__name__}"                                                          # 전송 오류의 종류만 기록
        (folder / "langfuse_error.txt").write_text(message, encoding="utf-8")
        print(message)

  # ---------- 4. 콘솔 한 줄 출력 ----------
    shown = " · ".join(f"{key} {value}" for key, value in metrics.items())                                           # "지표 값" 을 가운뎃점으로 연결
    print(f"[{iteration}] {shown} · {'채택' if accepted else '버림'} · {seconds:.0f}초")


# ==============================================================
# 개선 루프 본체: 기준선 채점 후 반복마다 Codex 후보 하나를 받아 재채점하고 좋아질 때만 채택
# 입력(키워드): 루프 이름, 작업 영역 폴더, 고칠 파일 이름, 보호 파일 목록, 채점·비교·종료 함수,
#   요약 지표 함수, 프롬프트, 반복·시간·인내 상한, 로그 폴더, dry_run
# 반환: {"best_report": 최고 점수, "history": 기록 폴더, "failed": 중단 사유 또는 None}
# region 실행 순서
# 1. 기준선(현재 설정)을 채점해 00 번 기록으로 남긴다.
# 2. 반복마다 작업 영역을 임시 폴더로 복사하고 feedback.json(튜닝 점수·실패 문항·버린 후보)을 넣는다.
# 3. Codex 는 임시 폴더에서만 일한다. 끝나면 고칠 파일 외에 바뀐 파일이 있거나 보호 파일 해시가 달라졌으면 즉시 멈춘다.
# 4. 후보를 채점하고 is_better 이면 실제 작업 영역에 반영(채택), 아니면 아무것도 쓰지 않는다 (원복 불필요).
# 5. 반복 상한·시간·연속 미개선(patience)·is_finished 조건이면 종료한다. dry_run 이면 1 단계 뒤 종료한다.
# 실제 작업 영역은 채택할 때만 바뀌므로 어떻게 끝나도 가장 좋았던 설정이 남는다.
# endregion
# ==============================================================
def run_improvement_loop(
    *,                                                                                                               # 이 뒤의 인자는 모두 이름을 붙여 넘겨야 함
    loop_name: str,                                                                                                  # 루프 이름 (search, input_guard)
    workspace_dir: Path,                                                                                             # Codex 작업 영역의 원본 폴더
    config_name: str,                                                                                                # Codex 가 고칠 파일 이름
    protected_paths: list[Path],                                                                                     # 바뀌면 안 되는 파일 목록
    score_candidate: Callable[[Path], dict],                                                                         # 후보 파일 -> 점수 사전
    is_better: Callable[[dict, dict], bool],                                                                         # (후보 점수, 최고 점수) -> 채택 여부
    is_finished: Callable[[dict], bool],                                                                             # 최고 점수 -> 종료 여부
    metrics_of: Callable[[dict], dict],                                                                              # 점수 사전 -> 요약 지표
    prompt: str,                                                                                                     # Codex 지시문
    max_iterations: int,                                                                                             # 최대 반복 수
    time_limit_minutes: float,                                                                                       # 새 반복을 시작할 수 있는 시간(분)
    patience: int,                                                                                                   # 연속 미개선 상한
    log_dir: Path,                                                                                                   # history 를 만들 폴더
    dry_run: bool = False                                                                                            # True 면 기준선만 기록
) -> dict:

  # ---------- 1. 실행 폴더와 보호 파일 해시 준비 ----------
    deadline = time.monotonic() + time_limit_minutes * 60                                                            # 이 시각 이후에는 새 반복을 시작하지 않음
    history = log_dir / "history" / time.strftime("%Y%m%d-%H%M%S")                                                   # 이번 실행의 기록 폴더
    history.mkdir(parents=True)                                                                                      # 같은 이름의 폴더가 있으면 오류 (기록을 덮어쓰지 않음)
    config_file = workspace_dir / config_name                                                                        # Codex 가 고칠 수 있는 유일한 파일 (실제 위치)

  # 보호 파일(채점기·실행기·평가 데이터·계약)의 시작 해시. 루프 도중 달라지면 멈춘다
    protected = {
        path: file_digest(path)                                                                                      # 파일 경로 -> 시작 시점 해시
        for path in protected_paths + [workspace_dir / "AGENTS.md"]                                                  # 호출자 목록에 계약 파일을 더함
        if path.exists()                                                                                             # 이 PC 에 없는 파일은 제외
    }

  # ---------- 2. 기준선 채점과 00 번 기록 ----------

    best_text = config_file.read_text(encoding="utf-8")                                                              # 지금까지 가장 좋은 설정·규칙 글
    baseline_started = time.monotonic()                                                                              # 기준선 채점 시간
    best = score_candidate(config_file)                                                                              # 기준선 점수
    (history / "00").mkdir()                                                                                         # 기준선 기록 폴더
    record_iteration(
        loop_name,                                                                                                   # 루프 이름
        0,                                                                                                           # 반복 번호 0 = 기준선
        best,                                                                                                        # 기준선 점수
        best_text,                                                                                                   # 후보 = 현재 설정
        best_text,                                                                                                   # 직전 최고도 같음 (diff 없음)
        True,                                                                                                        # 기준선은 채택으로 기록
        time.monotonic() - baseline_started,                                                                         # 채점에 걸린 초
        history / "00",                                                                                              # 반복 폴더
        metrics_of(best),                                                                                            # 요약 지표
        history,                                                                                                     # 실행 폴더
        prompt                                                                                                       # Codex 지시문
    )
    result = {"best_report": best, "history": history, "failed": None}                                               # 호출자에게 돌려줄 실행 결과

    if dry_run:                                                                                                      # Codex 없이 기준선과 feedback.json 만 확인
        (history / "00" / "feedback.json").write_text(
            json.dumps(
                {
                    **{key: value for key, value in best.items() if key != "items"},                                 # 문항별 결과(items)를 뺀 점수
                    "rejected": []                                                                                   # 아직 버린 후보 없음
                },
                ensure_ascii=False,                                                                                  # 한글을 그대로 저장
                indent=2
            ),
            encoding="utf-8")
        return result                                                                                                # 반복 없이 종료

  # ---------- 3. 개선 반복 ----------
    stale, rejected = 0, []                                                                                          # 연속 미개선 횟수, 버린 후보 (같은 것을 다시 내지 않게 Codex 에게 알림)

    try:

        for iteration in range(1, max_iterations + 1):                                                               # 1 번부터 최대 횟수까지

  # 목표 달성, 연속 미개선 상한, 시간 상한 중 하나라도 해당하면 새 반복을 시작하지 않는다.
            if is_finished(best) or stale >= patience or time.monotonic() >= deadline:
                break
            folder = history / f"{iteration:02d}"                                                                    # 이번 반복의 기록 폴더
            folder.mkdir()
            started = time.monotonic()                                                                               # 이번 반복 시작 시각

  # Codex 는 임시 폴더의 사본에서 일한다 (저장소와 숨긴 평가 세트가 작업 폴더에 없음)
            temp_root = Path(tempfile.mkdtemp(prefix="improve_"))                                                    # 새 임시 폴더
            work_dir = temp_root / "workspace"                                                                       # Codex 의 작업 폴더
            shutil.copytree(workspace_dir, work_dir)                                                                 # 현재 최고 설정이 든 작업 영역을 통째로 복사
            feedback = json.dumps(                                                                                   # Codex 에게 알려 줄 현재 상태
                {
                    **{key: value for key, value in best.items() if key != "items"},                                 # 최고 점수·실패 문항 (문항별 items 제외)
                    "rejected": rejected                                                                             # 이미 버린 후보 목록
                },
                ensure_ascii=False,
                indent=2
            )
            (work_dir / "feedback.json").write_text(feedback, encoding="utf-8")                                      # Codex 가 읽는 사본
            (folder / "feedback.json").write_text(feedback, encoding="utf-8")                                        # 기록용 사본
            before = folder_digests(work_dir)                                                                        # 실행 전 파일 해시

            try:
                timeout = max(30, min(CODEX_TIMEOUT_SECONDS, deadline - time.monotonic()))                           # 남은 시간과 호출 상한 중 작은 값, 최소 30초
                code = run_codex(work_dir, prompt, folder, timeout)                                                  # Codex 실행 -> 종료 코드
                after = folder_digests(work_dir)                                                                     # 실행 후 파일 해시
                candidate_file = work_dir / config_name                                                              # Codex 가 고친 후보 파일 (임시 폴더 안)
                candidate = candidate_file.read_text(encoding="utf-8-sig") if candidate_file.exists() else ""        # 파일이 지워졌으면 빈 문자열
            finally:
                shutil.rmtree(temp_root, ignore_errors=True)                                                         # 실패한 후보가 다음 실행에 남지 않게 임시 폴더 삭제

  # 고칠 파일 하나 외의 변경, 보호 파일 변경, 숨긴 세트 흔적이 있으면 후보를 보지 않고 멈춤
            changed_other = sorted(
                name for name in set(before) | set(after)                                                            # 실행 전후 어느 한쪽에라도 있는 파일
                if name != config_name and before.get(name) != after.get(name)                                       # 고칠 파일이 아닌데 생성·삭제·변경됨
            )
            changed_protected = [
                path.name for path, digest in protected.items()
                if file_digest(path) != digest                                                                       # 저장소의 보호 파일이 시작 때와 다름
            ]
            mentions = count_hidden_set_mentions(folder / "events.jsonl")                                            # 숨긴 세트 이름이 나온 횟수

            if code or changed_other or changed_protected or mentions or not candidate:                              # 실패 종료·위반·빈 후보
                reason = (f"returncode={code} changed_other={changed_other} changed_protected={changed_protected} "
                          f"hidden_mentions={mentions} empty_candidate={not candidate}")                             # 확인에 필요한 값을 모두 남김
                (folder / "FAILED.txt").write_text(reason, encoding="utf-8")
                result["failed"] = reason                                                                            # 호출자에게 중단 사유 전달
                print(f"[{iteration}] 멈춤 - {reason}. {folder} 를 확인하세요")
                break

  # 후보를 파일로 남긴 뒤 같은 채점기로 채점 (모양이 틀린 후보는 점수 없이 버림)
            candidate_path = folder / "candidate.json"                                                               # 채점기에 넘길 후보 파일
            candidate_path.write_text(candidate, encoding="utf-8")

            try:
                report = score_candidate(candidate_path)                                                             # 별도 프로세스 채점
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:        # 검사 실패·시간 초과·출력 오류
                report = {"error": ((getattr(error, "stderr", "") or str(error))[-500:])}                            # 오류 출력의 마지막 500자
            accepted = "error" not in report and is_better(report, best)                                             # 채점에 성공하고 더 좋을 때만
            record_iteration(
                loop_name,
                iteration,
                report,                                                                                              # 이번 후보의 점수 또는 오류
                candidate,                                                                                           # 이번 후보
                best_text,                                                                                           # 직전 최고 (아직 갱신 전)
                accepted,
                time.monotonic() - started,                                                                          # 반복 시간
                folder,
                metrics_of(report) if "error" not in report else {},                                                 # 실패한 후보는 지표 없음
                history,
                prompt
            )

            if accepted:                                                                                             # 개선된 후보만 실제 작업 영역에 반영
                config_file.write_text(candidate, encoding="utf-8")
                best_text, best, stale = candidate, report, 0                                                        # 최고 설정·점수 갱신, 미개선 횟수 초기화
            else:
                stale += 1                                                                                           # 연속 미개선 횟수 증가
                rejected.append({                                                                                    # 다음 feedback.json 에 알려 줄 버린 후보
                    "iteration": iteration,
                    "candidate": candidate,
                    "error": report.get("error", ""),                                                                # 성공한 채점은 빈 문자열
                    **(metrics_of(report) if "error" not in report else {})                                          # 채점된 후보는 지표를 함께 기록
                })
    except Exception as error:                                                                                       # 시간 초과 등 예기치 못한 오류도 기록하고 끝냄
        (history / "FAILED.txt").write_text(f"{type(error).__name__}: {error}", encoding="utf-8")
        result["failed"] = f"{type(error).__name__}: {error}"
        print("멈춤 -", type(error).__name__, "| 기록:", history)
    finally:
        (history / "best_config.json").write_text(best_text, encoding="utf-8")                                       # 어떻게 끝나든 가장 좋은 설정을 기록

  # ---------- 4. 결과 반환 ----------
    result["best_report"] = best                                                                                     # 반복 중 갱신된 최고 점수
    print("끝 - 가장 좋은 튜닝 점수:", metrics_of(best), "| 기록:", history)
    return result
