from hypothesis import settings

from .support import check_fixtures

settings.register_profile("offline", derandomize=True, database=None, deadline=None)
settings.load_profile("offline")


def pytest_sessionstart() -> None:
    check_fixtures()
