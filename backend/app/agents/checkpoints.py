"""Points de sauvegarde durables : un rapport en attente survit à un redémarrage.

Tables de LangGraph dans le schéma PostgreSQL `langgraph`, créé par les migrations.
"""

from functools import lru_cache

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agents.workflow import checkpoint_serializer
from app.core.config import get_settings


@lru_cache
def get_checkpointer() -> PostgresSaver:
    settings = get_settings()
    pool = ConnectionPool(
        min_size=1,
        max_size=4,
        open=True,
        kwargs={
            "host": settings.postgres_host,
            "port": settings.postgres_port,
            "dbname": settings.postgres_db,
            "user": settings.postgres_user,
            "password": settings.postgres_password.get_secret_value(),
            "options": "-c search_path=langgraph",
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    saver = PostgresSaver(pool, serde=checkpoint_serializer())
    saver.setup()
    return saver
