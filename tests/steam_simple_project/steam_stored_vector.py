"""테스트가 API 호출 없이 쓸 질문 벡터: DB 에 저장된 게임 임베딩 하나를 읽는다 (읽기 전용)."""

import json
import os

import psycopg
from dotenv import load_dotenv


def load_stored_vector(game_id: str) -> list[float]:
    load_dotenv()

    with psycopg.connect(os.environ["DB_URL"].replace("postgresql+psycopg://", "postgresql://")) as connection:
        connection.read_only = True
        row = connection.execute("SELECT embedding::text FROM steam_game_recommender.game WHERE game_id = %s",
                                 (game_id,)).fetchone()
    return json.loads(row[0])
