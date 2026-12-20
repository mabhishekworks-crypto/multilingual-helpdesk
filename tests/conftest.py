import pytest
from sqlalchemy.orm import Session

from app.database import init_db, make_engine


@pytest.fixture
def db():
    """A fresh in-memory database for each test."""
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()
