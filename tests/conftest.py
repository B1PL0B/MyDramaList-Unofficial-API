"""Shared test setup: import path, cache/API-key isolation, TestClient.

No network anywhere in the suite: API tests monkeypatch the scraper methods
on ``main.scraper`` with async fakes, parser tests run on synthetic HTML.
"""

import asyncio
import inspect
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main  # noqa: E402


def clear_cache():
    """Empty ``main.cache`` whatever clear/reset surface TTLCache exposes."""
    cache = main.cache
    for name in ("clear", "reset", "flush"):
        method = getattr(cache, name, None)
        if callable(method):
            result = method()
            if inspect.isawaitable(result):
                asyncio.run(result)
            return
    # Fallback: clear any dict-like store attributes directly.
    for attr in ("_store", "_cache", "_entries", "_data", "store", "cache"):
        store = getattr(cache, attr, None)
        if isinstance(store, dict):
            store.clear()


@pytest.fixture(autouse=True)
def isolated_app_state(monkeypatch):
    """Every test starts with an empty cache and no API key configured."""
    clear_cache()
    monkeypatch.setattr(main, "API_KEY", "")
    yield
    clear_cache()


@pytest.fixture()
def client():
    # raise_server_exceptions=False so the generic 500 envelope handler can
    # be asserted instead of the exception propagating into the test.
    # Not used as a context manager: lifespan shutdown (scraper.close) is
    # not what these tests exercise.
    return TestClient(main.app, raise_server_exceptions=False)
