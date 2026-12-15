"""Validation, cache and error-type tests (no network, no pytest-asyncio:
coroutines are driven with ``asyncio.run``)."""

import asyncio

import pytest

from cache import TTLCache, ttl_from_env
from errors import ScraperError
from validation import (
    validate_episode_number,
    validate_list_id,
    validate_page_limit,
    validate_people_id,
    validate_seasonal,
    validate_slug,
    validate_user_id,
)


# ---------------------------------------------------------------------------
# Validators: accept canonical input, reject junk with ScraperError(400).
# Return values are not asserted (validators may return the cleaned value
# or None); raising / not raising is the contract.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "slug", ["58651-run-on", "746993-my-demon", "1-a", "12345-drama-2"]
)
def test_validate_slug_accepts(slug):
    validate_slug(slug)


@pytest.mark.parametrize(
    "slug", ["", "   ", "../etc/passwd", "58651 run on", "!!!", "run on!", "/58651-run-on/extra"]
)
def test_validate_slug_rejects(slug):
    with pytest.raises(ScraperError) as excinfo:
        validate_slug(slug)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("people_id", ["14472-song-kang", "15843-li-yu-jie"])
def test_validate_people_id_accepts(people_id):
    validate_people_id(people_id)


@pytest.mark.parametrize("people_id", ["", "   ", "../14472-song-kang", "song kang!", "!!!"])
def test_validate_people_id_rejects(people_id):
    with pytest.raises(ScraperError) as excinfo:
        validate_people_id(people_id)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("list_id", ["1", "12345", "987654321"])
def test_validate_list_id_accepts(list_id):
    validate_list_id(list_id)


@pytest.mark.parametrize("list_id", ["", "abc", "-1", "12.5", "12a", "../123"])
def test_validate_list_id_rejects(list_id):
    with pytest.raises(ScraperError) as excinfo:
        validate_list_id(list_id)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("user_id", ["some_user1", "BIPLOB", "user123", "12345"])
def test_validate_user_id_accepts(user_id):
    validate_user_id(user_id)


@pytest.mark.parametrize("user_id", ["", "   ", "bad user!", "../admin", "user/name"])
def test_validate_user_id_rejects(user_id):
    with pytest.raises(ScraperError) as excinfo:
        validate_user_id(user_id)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("number", [1, 2, 16, 100])
def test_validate_episode_number_accepts(number):
    validate_episode_number(number)


@pytest.mark.parametrize("number", [0, -1, -100])
def test_validate_episode_number_rejects(number):
    with pytest.raises(ScraperError) as excinfo:
        validate_episode_number(number)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("year,quarter", [(2024, 1), (2023, 4), (2026, 2)])
def test_validate_seasonal_accepts(year, quarter):
    validate_seasonal(year, quarter)


@pytest.mark.parametrize("year,quarter", [(2024, 0), (2024, 5), (2024, -1), (0, 1)])
def test_validate_seasonal_rejects(year, quarter):
    with pytest.raises(ScraperError) as excinfo:
        validate_seasonal(year, quarter)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize("page,limit", [(1, 1), (1, 20), (2, 10), (10, 50)])
def test_validate_page_limit_accepts(page, limit):
    validate_page_limit(page, limit)


@pytest.mark.parametrize("page,limit", [(0, 20), (-1, 20), (1, 0), (1, -5), (1, 10000)])
def test_validate_page_limit_rejects(page, limit):
    with pytest.raises(ScraperError) as excinfo:
        validate_page_limit(page, limit)
    assert excinfo.value.status_code == 400


# ---------------------------------------------------------------------------
# ScraperError shape (the envelope itself is asserted in test_api.py)
# ---------------------------------------------------------------------------
def test_scraper_error_attributes():
    error = ScraperError(404, "not_found", "Try another slug.", detail="No such drama")
    assert error.status_code == 404
    assert error.error_type == "not_found"
    assert error.suggested_action == "Try another slug."
    assert error.detail == "No such drama"
    assert isinstance(error, Exception)


def test_scraper_error_detail_defaults_empty():
    error = ScraperError(400, "invalid_slug", "Use the {id}-{name} slug format.")
    assert error.detail == ""


# ---------------------------------------------------------------------------
# ttl_from_env
# ---------------------------------------------------------------------------
def test_ttl_from_env_reads_environment(monkeypatch):
    monkeypatch.setenv("MDL_CACHE_TTL_TEST_ONLY", "123")
    assert ttl_from_env("MDL_CACHE_TTL_TEST_ONLY", 300) == 123


def test_ttl_from_env_falls_back_when_unset(monkeypatch):
    monkeypatch.delenv("MDL_CACHE_TTL_TEST_ONLY", raising=False)
    assert ttl_from_env("MDL_CACHE_TTL_TEST_ONLY", 300) == 300


def test_ttl_from_env_falls_back_when_invalid(monkeypatch):
    monkeypatch.setenv("MDL_CACHE_TTL_TEST_ONLY", "not-a-number")
    assert ttl_from_env("MDL_CACHE_TTL_TEST_ONLY", 300) == 300


# ---------------------------------------------------------------------------
# TTLCache
# ---------------------------------------------------------------------------
def test_cache_miss_then_hit():
    async def scenario():
        cache = TTLCache()
        calls = []

        async def factory():
            calls.append(1)
            return {"value": 42}

        data, hit, age = await cache.get_or_fetch("key", 60, factory)
        assert data == {"value": 42}
        assert hit is False
        assert age >= 0

        data, hit, age = await cache.get_or_fetch("key", 60, factory)
        assert data == {"value": 42}
        assert hit is True
        assert age >= 0
        assert len(calls) == 1, "factory must not run again on a hit"

    asyncio.run(scenario())


def test_cache_keys_are_independent():
    async def scenario():
        cache = TTLCache()

        async def factory_a():
            return "a"

        async def factory_b():
            return "b"

        assert (await cache.get_or_fetch("a", 60, factory_a))[0] == "a"
        data, hit, _age = await cache.get_or_fetch("b", 60, factory_b)
        assert data == "b"
        assert hit is False

    asyncio.run(scenario())


def test_cache_expired_entry_refetches():
    async def scenario():
        cache = TTLCache()
        calls = []

        async def factory():
            calls.append(1)
            return len(calls)

        assert (await cache.get_or_fetch("key", 0.05, factory))[0] == 1
        await asyncio.sleep(0.07)
        data, hit, _age = await cache.get_or_fetch("key", 0.05, factory)
        assert data == 2
        assert hit is False
        assert len(calls) == 2

    asyncio.run(scenario())


def test_cache_stale_if_error_serves_expired_value():
    async def scenario():
        cache = TTLCache()

        async def good_factory():
            return {"value": "fresh"}

        async def failing_factory():
            raise RuntimeError("upstream down")

        data, hit, _age = await cache.get_or_fetch("key", 0.05, good_factory)
        assert data == {"value": "fresh"}
        assert hit is False

        await asyncio.sleep(0.07)  # entry is now expired/stale
        data, hit, age = await cache.get_or_fetch(
            "key", 0.05, failing_factory, stale_if_error=True
        )
        assert data == {"value": "fresh"}, "stale value must be served on error"
        assert age > 0

    asyncio.run(scenario())


def test_cache_error_without_stale_entry_propagates():
    async def scenario():
        cache = TTLCache()

        async def failing_factory():
            raise RuntimeError("upstream down")

        with pytest.raises(RuntimeError):
            await cache.get_or_fetch("missing", 60, failing_factory)

    asyncio.run(scenario())


def test_cache_no_stampede_under_concurrency():
    async def scenario():
        cache = TTLCache()
        calls = []

        async def slow_factory():
            calls.append(1)
            await asyncio.sleep(0.05)
            return {"value": "shared"}

        results = await asyncio.gather(
            *[cache.get_or_fetch("hot-key", 60, slow_factory) for _ in range(5)]
        )
        assert len(calls) == 1, "concurrent misses must collapse into one fetch"
        assert all(data == {"value": "shared"} for data, _hit, _age in results)

    asyncio.run(scenario())
