"""Steam Simple Project GraphRAG 검증. Mock 없이 실제 입력으로 확인한다.

기본 실행은 DB·API 를 쓰지 않는다. RUN_NEO4J_INTEGRATION=1 이면 실제 Neo4j 검색 결과를
기존 simple_graph 패키지와 비교한다 (읽기 전용).
"""

import importlib
import inspect
import os
from pathlib import Path

import pytest
from kiwipiepy import Kiwi
from steam_stored_vector import load_stored_vector

BASE = "steam_game_recommender_postgresql"
PACKAGE = "simple_project_graph"
SOURCE = Path(__file__).resolve().parents[2] / "src" / BASE

# RAG 패키지와 그래프 패키지에서 바이트까지 같아야 하는 파일
SHARED_FILES = ["request_controller.py", "game_search_service.py", "game_answer_service.py", "game_workflow_service.py",
                "advanced_search_service.py", "game_verification_service.py", "game_guard_service.py",
                "golden_dataset_repository.py", "tracing.py", "result_view.py",
                "guardrails_config/chat/config.yml", "guardrails_config/documents/config.yml"]

NAMES = [
    {"id": "1", "name": "Portal 2", "kor_name": "포탈 2"},
    {"id": "2", "name": "Portal", "kor_name": "포탈"},
    {"id": "3", "name": "Rust", "kor_name": "러스트"},
    {"id": "4", "name": "Slay the Spire", "kor_name": None},
]


def load(name: str):
    return importlib.import_module(f"{BASE}.{PACKAGE}.{name}")


def test_public_contract():
    parameters = inspect.signature(load("game_graph_controller").recommend_graph_games).parameters
    assert list(parameters) == ["question", "search_only", "search_scope", "technique"]
    assert parameters["search_scope"].default == "evaluation"


def test_shared_files_are_identical_to_rag_package():

    for name in SHARED_FILES:
        assert (SOURCE / PACKAGE / name).read_bytes() == (SOURCE / "simple_project" / name).read_bytes(), name


def test_does_not_import_other_modules():

    for path in (SOURCE / PACKAGE).glob("*.py"):

        for line in path.read_text(encoding="utf-8").splitlines():

            if line.startswith(("from ", "import ")):
                module = line.split()[1]
                assert not module.startswith(BASE) or module.startswith(f"{BASE}.{PACKAGE}."), (path.name, line)


@pytest.mark.parametrize("question, names", [
    ("Portal 2와 비슷한 게임", ["Portal 2"]),                    # "Portal 2" 안의 "Portal" 은 따로 세지 않는다
    ("포탈 같은 게임 추천", ["Portal"]),
    ("일러스트가 예쁜 게임", []),                                  # "일러스트" 안의 "러스트" 는 게임 이름이 아니다
    ("slay the spire랑 러스트 비교", ["Slay the Spire", "Rust"]),
    ("퍼즐 게임", []),
])
def test_seed_game_matching(question, names):
    assert [game["name"] for game in load("game_graph_search_service").match_game_names(question, NAMES)] == names


@pytest.mark.parametrize("state, action", [
    ({"search_only": False}, "search_worker"),
    ({"search_only": True, "ranked_games": []}, "graph_worker"),
    ({"search_only": True, "ranked_games": [], "evidence": {}}, "finish"),
    ({"search_only": False, "ranked_games": [], "evidence": {}}, "answer_generation"),
    ({"search_only": False, "ranked_games": [], "evidence": {}, "answer": "a"}, "verification"),
    ({"search_only": False, "ranked_games": [], "evidence": {}, "answer": "a", "status": "ANSWERED"}, "finish"),
    ({"search_only": False, "ranked_games": None, "evidence": None, "answer": None}, "search_worker"),
])
def test_supervisor_next_action(state, action):
    assert load("game_supervisor_service").next_action(state) == action


def test_supervisor_step_limit():
    module = load("game_supervisor_service")

    with pytest.raises(module.SupervisorStepLimit):
        module.GameSupervisorService(None).decide({"search_only": False, "decisions": [{}] * module.MAX_SUPERVISOR_STEPS})


def test_workflow_has_supervisor_and_graph_worker():
    workflow = load("game_graph_workflow_service").GameGraphWorkflowService(None, None, None, None, None, None)
    nodes = set(workflow.build().get_graph().nodes)
    assert {"input_guard", "supervisor", "search_worker", "graph_worker", "answer_generation", "verification",
            "output_guard"} <= nodes
    assert workflow.after_supervisor({"next_action": "finish"}) == "output_guard"
    assert workflow.after_supervisor({"next_action": "graph_worker"}) == "graph_worker"


# LangGraph 는 노드의 입력 스키마에 있는 키만 노드에 넘긴다. 물려받은 노드도 개념 근거(evidence)를 받아야
# 답변 프롬프트에 근거가 들어가고, 재검색 때 근거를 다시 조회한다.
def test_every_node_receives_the_graph_state():
    module = load("game_graph_workflow_service")
    graph = module.GameGraphWorkflowService(None, None, None, None, None, None).build()

    for name, node in graph.builder.nodes.items():
        assert node.input_schema is module.GraphRecommendState, name


def test_invalid_input_is_rejected():
    recommend = load("game_graph_controller").recommend_graph_games

    for arguments in ({"question": " "}, {"question": "q", "search_scope": "all"}, {"question": "q", "technique": "x"}):

        with pytest.raises(ValueError):
            recommend(**arguments)


def test_screen_renders_without_running_a_request():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(SOURCE / PACKAGE / "streamlit_app.py"), default_timeout=60).run()
    assert not app.exception
    assert [button.label for button in app.button] == ["검색 실행", "질문하기"]


# 질문 벡터는 API 호출 없이 PostgreSQL 에 저장된 게임 임베딩 하나를 입력으로 쓴다.
@pytest.mark.skipif(os.getenv("RUN_NEO4J_INTEGRATION") != "1", reason="실제 Neo4j 검색 비교 (RUN_NEO4J_INTEGRATION=1)")
def test_real_graph_search_matches_simple_graph():
    simple_search = importlib.import_module(f"{BASE}.simple_graph.game_graph_search_service")
    simple_repository = importlib.import_module(f"{BASE}.simple_graph.game_repository")
    vector = load_stored_vector("20261120_000016")
    question = "《Celeste》와 비슷한 게임을 추천해줘"
    ids = load("golden_dataset_repository").load_search_scope_game_ids()
    repository = load("game_repository").GameRepository()
    service = load("game_graph_search_service").GameGraphSearchService(None, repository, ids)
    session = simple_repository.create_neo4j_session()

    def ids_of(rankings):
        return {name: [game["id"] for game in games] for name, games in rankings.items()}

    try:
        mine = service.search(question, vector)
        games = simple_repository.load_games(session, ids)
        theirs = simple_search.search_graph_hybrid(session, question, vector, ids, games, Kiwi())
        assert ids_of(mine) == ids_of(theirs)

        seeds = service.find_seed_games(question)
        assert [seed["id"] for seed in seeds] == ["20261120_000016"]
        linked = service.search_multihop(question, vector)
        assert linked and all(game["id"] != "20261120_000016" for game in linked)
        assert linked[0]["paths"]
    finally:
        simple_repository.close_neo4j_session(session)
        repository.close()
