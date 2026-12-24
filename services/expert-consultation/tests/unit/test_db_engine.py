from app.db import create_db_engine
from tests.unit.settings import make_settings


def test_the_pool_takes_its_size_overflow_and_timeout_from_the_settings():
    settings = make_settings(db_pool_size=3, db_max_overflow=1, db_pool_timeout_seconds=7.5)

    engine = create_db_engine(settings)

    assert (engine.pool.size(), engine.pool._max_overflow, engine.pool._timeout) == (3, 1, 7.5)
