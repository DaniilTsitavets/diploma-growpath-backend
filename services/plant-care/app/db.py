from typing import Any

from fastapi import Request
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine

from app.config import Settings


def create_db_engine(settings: Settings) -> Engine:
    return create_engine_for_url(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
    )


def create_engine_for_url(database_url: SecretStr, **pool_options: Any) -> Engine:
    """The import and export commands pass no pool options and keep the SQLAlchemy defaults."""
    return create_engine(
        database_url.get_secret_value(),
        pool_pre_ping=True,
        **pool_options,
        # Day boundaries and `now()` arithmetic must not depend on the server setting.
        connect_args={"options": "-c timezone=UTC"},
    )


def get_engine(request: Request) -> Engine:
    return request.app.state.engine
