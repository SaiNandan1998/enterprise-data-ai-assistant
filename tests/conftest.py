import pytest

from assistant.config import get_settings


@pytest.fixture(scope="session", autouse=True)
def built_environment():
    """Build the warehouse + index once per test session if they're missing."""
    s = get_settings()
    if not (s.duckdb_path.exists() and s.vector_db_path.exists()):
        from assistant.bootstrap import main

        main()
    return s


@pytest.fixture(scope="session")
def assistant(built_environment):
    from assistant.agent.factory import build_assistant

    return build_assistant(built_environment)
