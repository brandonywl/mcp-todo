import pytest

from todo_app.db import create_session_factory


@pytest.fixture
def session_factory(tmp_path):
    return create_session_factory(tmp_path / "test.db")


@pytest.fixture
def session(session_factory):
    with session_factory() as s:
        yield s
