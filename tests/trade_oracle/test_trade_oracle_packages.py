"""Oracle 판 업무 패키지의 구조 약속: 서로 import 하지 않고, Project 두 패키지의 공통 파일은 내용이 같다.

simple·simple_graph 는 TCA_ 모델로 다시 개발해 파일을 공유하지 않는다 (test_trade_tca_simple*.py 에서 검증).
simple_project 는 simple 의 검색 계층을 복사해 TCA_ 로 옮겼으므로 데이터·검색 파일과 워크플로가 다르다
(test_trade_tca_simple_project*.py). Multi-Agent 로 바꾸며 답변·검증·화면도 달라졌고,
simple_project_graph 는 여기에 Graph Agent 를 더했고, 운영 기능 파일(추적·요청 처리·Guardrails·고급 검색)은 두 패키지가 같다.

이 모듈은 파일·AST·SQL 문자열만 검사하며 Oracle·Neo4j·LLM 서비스에는 접속하지 않는다.
"""

import ast                                                                                                              # Python 파일의 import 문을 실행 없이 분석한다
import re                                                                                                               # 업무 패키지 참조 문자열과 위험 SQL을 검사한다
from importlib.util import resolve_name                                                                                 # 상대 import를 절대 모듈 경로로 정규화한다
from pathlib import Path                                                                                                # 패키지 루트와 검사 대상 파일 경로를 구성한다

import os
import pytest                                                                                                           # 패키지 조합별 동일성 검사를 반복 실행한다

from trade_compliance_assistant.tools.data_pipeline.apply_ddl import DDL_NAME, statements            # DDL 파서의 허용·거부 규칙을 실제 함수로 검사
from trade_compliance_assistant.tools.data_pipeline.ddl_dir import ddl_file                                         # 환경 변수로 지정한 DDL 위치

ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"                # 네 독립 업무 패키지의 공통 경로
ALL = ("simple", "simple_graph", "simple_project", "simple_project_graph")                                              # import 독립성을 확인할 네 패키지
PROJECT = ("simple_project", "simple_project_graph")                                                                    # 기존 동일성 검사를 적용할 Project 쌍
SHARED = [                                                                                                              # 동일 바이트를 유지해야 하는 Project 공통 운영 파일의 비교 입력 목록
    # 각 운영 파일 경로를 Project 두 패키지와 짝지어 매개변수 테스트 데이터로 구성한다.
    *((name, PROJECT) for name in ("tracing.py", "service/trade_guard_service.py",
                                   "service/advanced_search_service.py", "service/guardrails_config/chat/config.yml",
                                   "service/guardrails_config/documents/config.yml")),
]

needs_ddl = pytest.mark.skipif(not os.environ.get("TCA_DDL_DIR", "").strip(), reason="TCA_DDL_DIR 이 없어 DDL 파일을 읽지 않음")


# ==============================================================
# 지정 파일의 바이트 내용이 Project 두 패키지에서 같은지 검사
# ==============================================================
@pytest.mark.parametrize(("name", "packages"), SHARED, ids=[name for name, _ in SHARED])
def test_shared_files_are_identical(name, packages):
    # 입력: 파일 상대 경로와 비교 대상 패키지 목록
    contents = {(ROOT / package / name).read_bytes().replace(b"\r\n", b"\n") for package in packages}                   # CRLF/LF 차이만 정규화한 뒤 파일 바이트를 비교
    assert len(contents) == 1, f"{name} 의 내용이 패키지마다 다릅니다."                                                              # 실제 내용이 다른 파일이 하나라도 있으면 실패


# ==============================================================
# 각 업무 패키지의 Python import가 나머지 업무 패키지를 참조하지 않는지 AST로 검사
# ==============================================================
@pytest.mark.parametrize("package", ALL)
def test_business_packages_do_not_import_each_other(package):
    prefix = "trade_compliance_assistant"                                                            # 전체 패키지 경로 앞부분
    others = {f"{prefix}.{other}" for other in ALL if other != package}                                                 # 현재 패키지를 제외한 금지 대상 절대 경로

    for path in (ROOT / package).rglob("*.py"):                                                                         # 패키지 안의 모든 Python 파일을 실행 없이 훑음
        relative = path.relative_to(ROOT)                                                                               # 실패 메시지에 저장소 내부 상대 경로 표시
        context = ".".join((prefix, *relative.parts[:-1]))                                                              # 상대 import 해석을 위한 현재 파일의 모듈 경로

        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):                                              # 소스를 실행하지 않고 AST의 import 선언만 순회
            if isinstance(node, ast.Import):                                                                            # import a, b 형식의 절대 모듈 경로 처리
                targets = [alias.name for alias in node.names]                                                          # import a, b 형식의 각 절대 모듈 이름
            elif isinstance(node, ast.ImportFrom):                                                                      # from a import b 형식과 상대 import 처리
                module = node.module or ""                                                                              # 생략될 수 있는 모듈 이름을 빈 문자열로 통일
                if node.level:                                                                                          # level이 1 이상이면 현재 패키지 기준 상대 경로
                    module = resolve_name("." * node.level + module, context)                                           # 점 개수와 현재 패키지로 상대 경로를 절대 경로로 계산
                targets = [module, *(f"{module}.{alias.name}" for alias in node.names)]                                 # from 절의 모듈과 명시적으로 가져온 이름을 검사 대상으로 구성
            else:                                                                                                       # import와 관계없는 AST 노드는 검사하지 않음
                continue                                                                                                # 다음 구문 노드로 이동

            for target in targets:                                                                                      # 정규화한 import 후보 각각을 금지 목록과 비교
                # import를 실행하지 않고 구문 트리의 이름만 금지 목록과 비교한다.
                assert not any(target == other or target.startswith(f"{other}.") for other in others), (                # 다른 업무 패키지의 절대·상대 import가 없는지 검사
                    relative.as_posix(), node.lineno, target)


# ==============================================================
# 저장소 Python 소스가 PostgreSQL 업무 구현을 문자열로 참조하지 않는지 검사
# ==============================================================
def test_does_not_import_postgresql_implementation():

    for path in ROOT.rglob("*.py"):                                                                                     # 네 독립 패키지의 Python 소스를 대상으로 순회
        # 지정된 데이터 경로 문자열은 업무 import가 아니므로 제거한 뒤 참조 여부만 확인한다.
        assert "trade_compliance_assistant_postgresql" not in re.sub(                                                   # 경로 조립 문자열은 제외하고 금지된 업무 모듈 참조를 검사
            r"\"data\" / \"trade_compliance_assistant_postgresql\"", "", path.read_text(encoding="utf-8")), path.name


# ==============================================================
# DDL 파서가 위험하거나 스키마 없는 DDL을 거부하는지 검사
# ==============================================================
def test_ddl_parser_rejects_unsafe_statements():
    # pytest.raises는 지정 예외가 실제로 발생해야 통과하며, 아래 문자열을 DB에 실행하지 않는다.
    with pytest.raises(ValueError):                                                                                     # 파괴적 DDL은 파서 단계에서 거부되어야 함
        statements("DROP TABLE TRADE_COMPLIANCE_ASSISTANT.TC_COUNTRY;")                                                 # SQL 텍스트만 파서에 전달하며 DB에는 실행하지 않음

    with pytest.raises(ValueError):                                                                                     # 스키마명을 생략한 DDL도 승인하지 않음
        statements("CREATE TABLE IF NOT EXISTS TC_COUNTRY (X NUMBER);")                                                 # 스키마 생략


# ==============================================================
# 보관한 DDL 이 무역 스키마의 허용 객체만 만드는지 검사
# ==============================================================
@needs_ddl
def test_ddl_only_creates_objects_in_the_trade_schema():
    found = statements(ddl_file(DDL_NAME).read_text(encoding="utf-8"))                                                            # 보관된 DDL 파일을 파서에 전달해 허용 문장만 추출
    assert sum(item.startswith("CREATE TABLE") for item in found) == 16                                                 # 무역 스키마의 승인 테이블 문장 수를 확인
    assert sum(item.startswith("CREATE SEQUENCE") for item in found) == 4                                               # 식별자 시퀀스 문장 수를 확인
