"""Steam Simple Project(PostgreSQL RAG) 검증. Mock 없이 실제 입력으로 확인한다.

기본 실행은 DB·API 를 쓰지 않는다. STEAM_PG_INTEGRATION=1 이면 실제 PostgreSQL 검색 결과를
기존 simple 패키지와 비교한다 (읽기 전용).
"""

import importlib
import inspect
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from time import perf_counter

import pytest
from kiwipiepy import Kiwi
from langgraph.graph import END

from common.background_loop import run_in_background_loop
from steam_stored_vector import load_stored_vector

BASE = "steam_game_recommender_postgresql"
PACKAGE = "simple_project"
SOURCE = Path(__file__).resolve().parents[2] / "src" / BASE

GAMES = [
    {"id": "20261120_000001", "text": "산을 오르는 플랫폼 게임. 매들린이 셀레스트 산에 오른다."},
    {"id": "20261120_000002", "text": "친구와 협동하는 퍼즐 게임. 포탈 건을 사용한다."},
    {"id": "20261120_000003", "text": "생존 게임. 자원을 모으고 기지를 짓는다."},
]
GUARD_PACKAGES = ["simple_project", "simple_project_graph"]


def load(name: str, package: str = PACKAGE):
    return importlib.import_module(f"{BASE}.{package}.{name}")


def test_public_contract():
    parameters = inspect.signature(load("game_controller").recommend_games).parameters
    assert list(parameters) == ["question", "search_only", "technique"]
    assert parameters["search_only"].default is False
    assert parameters["technique"].default is None


# 다른 모듈(simple, simple_graph, evaluation 등)을 import 하지 않는다. Common 과 자기 패키지만 쓴다.
def test_does_not_import_other_modules():

    for path in (SOURCE / PACKAGE).glob("*.py"):

        for line in path.read_text(encoding="utf-8").splitlines():

            if line.startswith(("from ", "import ")):
                module = line.split()[1]
                assert not module.startswith(BASE) or module.startswith(f"{BASE}.{PACKAGE}."), (path.name, line)


def test_rrf_fusion_orders_by_combined_rank():
    fused = load("game_search_service").rrf_fusion([GAMES, GAMES[::-1][:2]], 3)
    assert [game["id"][-1] for game in fused] == ["3", "2", "1"]


def test_rerank_response_validation():
    validate = load("game_search_service").validate_ranked_ids
    assert validate(["b", "a"], ["a", "b"]) == ["b", "a"]

    for wrong in (["a"], ["a", "a"], ["a", "c"], "ab", [1, 2]):

        with pytest.raises(ValueError):
            validate(wrong, ["a", "b"])


# 인용이 없는 답변은 LLM 없이 코드가 탈락시킨다: 한 번 재생성하고, 다시 실패하면 보류한다.
def test_verification_recovers_once_then_withholds():
    module = load("game_verification_service")
    service = module.GameVerificationService(None)
    state = {"answer": "인용 없는 답변", "ranked_games": GAMES}
    first = service.review(state)
    assert first["recovery"] == "regenerate" and first["answer"] is None and "status" not in first
    second = service.review({**state, "recovery": "regenerate", "verification": first["verification"]})
    assert second["status"] == "WITHHELD" and second["answer"] == module.WITHHELD_ANSWER
    assert second["verification"]["attempts"] == 2
    assert second["verification"]["withheld_reason"] == "unsupported_claims"


def test_workflow_routes():
    workflow = load("game_workflow_service").GameWorkflowService(None, None, None, None, None)
    nodes = set(workflow.build().get_graph().nodes)
    assert {"input_guard", "search_worker", "answer_generation", "verification", "output_guard"} <= nodes
    assert "supervisor" not in nodes
    assert workflow.after_input({"status": "BLOCKED"}) == END
    assert workflow.after_input({}) == "search_worker"
    assert workflow.after_search({"search_only": True}) == "output_guard"
    assert workflow.after_search({"search_only": False}) == "answer_generation"
    assert workflow.after_search({"search_only": False, "status": "WITHHELD"}) == "output_guard"
    assert workflow.after_answer({"status": "BLOCKED"}) == "output_guard"
    assert workflow.after_answer({}) == "verification"
    assert workflow.after_verification({"status": "ANSWERED"}) == "output_guard"
    assert workflow.after_verification({"ranked_games": None}) == "search_worker"
    assert workflow.after_verification({"ranked_games": GAMES, "answer": None}) == "answer_generation"


def test_invalid_input_is_rejected_before_any_resource():
    recommend = load("game_controller").recommend_games

    with pytest.raises(ValueError):
        recommend("   ")

    with pytest.raises(ValueError):
        recommend("질문", technique="unknown")


def test_each_request_has_its_own_objects():
    controller = load("game_controller").GameController()
    first, second = controller.create_repository(), controller.create_repository()
    assert first is not second
    a, b = controller.build_workflow(None, first), controller.build_workflow(None, second)
    assert a.search is not b.search and a.search.repository is first and b.search.repository is second
    first.close()                                                   # 접속한 적이 없어도 안전하게 닫힌다


# 골든 데이터셋은 저장소에 없다. 파일이 없어도 화면과 CLI 는 직접 입력으로 동작해야 한다.
@pytest.mark.parametrize("package", GUARD_PACKAGES)
def test_missing_golden_dataset_gives_no_questions(package, tmp_path, monkeypatch):
    module = load("golden_dataset_repository", package)
    monkeypatch.setattr(module, "GOLDEN_DATASET_PATH", tmp_path / "missing.jsonl")
    assert module.load_golden_questions() == {}
    assert len(module.load_search_scope_game_ids()) == 200          # 검색 범위 manifest 는 저장소에 있다


def test_screen_renders_without_running_a_request():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(SOURCE / PACKAGE / "streamlit_app.py"), default_timeout=60).run()
    assert not app.exception
    assert [button.label for button in app.button] == ["검색 실행", "질문하기"]


# 질문 벡터는 API 호출 없이 DB 에 저장된 게임 임베딩 하나를 입력으로 쓴다.
@pytest.mark.skipif(os.getenv("STEAM_PG_INTEGRATION") != "1", reason="실제 PostgreSQL 검색 비교 (STEAM_PG_INTEGRATION=1)")
def test_real_database_search_matches_simple():
    simple_search = importlib.import_module(f"{BASE}.simple.game_search_service")
    simple_repository = importlib.import_module(f"{BASE}.simple.game_repository")
    question = "《Celeste》에서 매들린이 오르려는 산의 이름은 무엇인가요?"
    ids = load("golden_dataset_repository").load_search_scope_game_ids()
    repository = load("game_repository").GameRepository()
    vector = load_stored_vector("20261120_000016")
    session = simple_repository.create_postgres_session()

    try:
        mine = load("game_search_service").GameSearchService(None, repository, ids).search(question, vector)
        games = simple_repository.load_games(session, ids)
        theirs = simple_search.search_games(session, question, vector, ids, games, Kiwi())
    finally:
        session.database_manager.close()
        repository.close()
    assert {name: [game["id"] for game in value] for name, value in mine.items()} == \
           {name: [game["id"] for game in value] for name, value in theirs.items()}


# 첫 요청들이 겹쳐도 NeMo 객체는 하나만 만들어 함께 쓴다 (API 호출 없음).
# 전역 등록은 프로세스에서 한 번이므로 새 프로세스에서 확인한다.
@pytest.mark.parametrize("package", GUARD_PACKAGES)
def test_first_concurrent_requests_share_one_rails_object(package):
    code = (
        "from concurrent.futures import ThreadPoolExecutor\n"
        "from common.background_loop import run_in_background_loop\n"
        f"from {BASE}.{package}.game_guard_service import GameGuardService\n"
        "with ThreadPoolExecutor(max_workers=4) as pool:\n"
        "    found = list(pool.map(lambda _: run_in_background_loop(GameGuardService().get_rails('chat'), 120), range(4)))\n"
        "assert len({id(rails) for rails in found}) == 1\n"
    )
    environment = {**os.environ, "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY") or "sk-not-used"}
    completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180, env=environment)
    assert completed.returncode == 0, completed.stderr[-800:]


# 연결은 받지만 응답하지 않는 실제 서버: 상한 시간에 작업을 취소하고 통과시키지 않는다.
@pytest.mark.parametrize("package", GUARD_PACKAGES)
def test_silent_model_server_times_out_and_fails_closed(package, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-real-key")
    module = load("game_guard_service", package)
    shutil.copytree(module.GameGuardService().config_root, tmp_path, dirs_exist_ok=True)

    with socket.create_server(("127.0.0.1", 0)) as server:
        url = f"http://127.0.0.1:{server.getsockname()[1]}/v1"

        for path in tmp_path.rglob("config.yml"):
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace("      max_retries: 0", f"      max_retries: 0\n      base_url: {url}"), encoding="utf-8")
        service = module.GameGuardService(tmp_path)
        run_in_background_loop(service.get_rails("chat"), 120)                     # 객체 생성 시간은 상한에서 뺀다
        monkeypatch.setattr(module, "CHECK_TIMEOUT_SECONDS", 2)
        started = perf_counter()

        with pytest.raises(RuntimeError, match="guard_unavailable"):
            service.check_input("게임 추천")
        assert 1.5 < perf_counter() - started < 15


# 평가 도구가 두 패키지의 진입점을 실제로 찾을 수 있고, 평가 질문을 읽을 수 있어야 한다.
def test_evaluation_tool():
    tool = importlib.import_module(f"{BASE}.tools.evaluate_simple_project")

    for package in tool.PACKAGES:
        module = "game_graph_controller" if package.endswith("graph") else "game_controller"
        function = "recommend_graph_games" if package.endswith("graph") else "recommend_games"
        assert callable(getattr(tool.load(f"{package}.{module}"), function))
    independent = [question for question in tool.load_questions() if question["group"] == "independent"]
    assert len(independent) == 17
