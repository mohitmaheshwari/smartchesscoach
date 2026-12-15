"""Shared pytest fixtures for backend tests"""
import pytest
import requests
import os

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://coaching-board.preview.emergentagent.com')


@pytest.fixture
def api_client():
    """Shared requests session"""
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    return session


@pytest.fixture
def authenticated_session():
    """Session with dev login authentication"""
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    
    # Authenticate via dev login
    res = session.get(f"{BASE_URL}/api/auth/dev-login")
    if res.status_code != 200:
        pytest.skip("Dev login failed - skipping authenticated tests")
    
    return session


@pytest.fixture(autouse=True)
def _clear_coaching_facts_cache():
    """The coaching moment-facts cache is process-global and keyed on the
    position, so two test files using the same FEN shared one entry and a test
    that asserted "no engine" got a cached answer instead. Correct in
    production -- the same board really does have the same evidence whoever
    asks -- and wrong between tests."""
    try:
        from services.coaching_moment_facts import clear_facts_cache
    except Exception:                                      # noqa: BLE001
        yield
        return
    clear_facts_cache()
    yield
    clear_facts_cache()


@pytest.fixture(autouse=True)
def _practice_grading_without_an_engine(monkeypatch):
    """Practice grading asks an engine whether a move outside the stored answers
    is just as good (verified_puzzle_runtime._as_good_as_the_answer). Whether a
    test passes must not depend on Stockfish being installed, so every test
    grades from the stored answers alone. A test that wants the engine's
    answer patches the function itself."""
    try:
        from services import verified_puzzle_runtime
    except Exception:                                      # noqa: BLE001
        yield
        return
    monkeypatch.setattr(verified_puzzle_runtime, "_as_good_as_the_answer",
                        lambda *args, **kwargs: False)
    yield
