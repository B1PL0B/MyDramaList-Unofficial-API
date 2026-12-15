"""API tests: FastAPI TestClient with monkeypatched scraper methods.

No network: every scraper method a route can reach is replaced with an
async fake on ``main.scraper``; ``main.cache`` is cleared and ``main.API_KEY``
reset by the autouse fixture in conftest.py.
"""

import main
from errors import ScraperError


def make_fake(result=None, exc=None):
    """Async scraper-method fake plus its call log: ``(fake, calls)``."""
    calls = []

    async def fake(*args, **kwargs):
        calls.append((args, kwargs))
        if exc is not None:
            raise exc
        return result

    return fake, calls

SLUG = "58651-run-on"
SEARCH_RESULT = {
    "results": [
        {
            "title": "Run On",
            "slug": SLUG,
            "year": "2020",
            "image": "https://i.mydramalist.com/run-on_3m.jpg",
            "rating": "8.5",
            "url": f"https://mydramalist.com/{SLUG}",
        }
    ],
    "total": 1,
}


def assert_envelope(body, code):
    assert body["code"] == code
    assert body["error"] is True
    assert isinstance(body["description"], str)
    assert body["description"]


# ---------------------------------------------------------------------------
# Health / root
# ---------------------------------------------------------------------------
def test_health_reports_beta_version(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["version"] == "1.2.0-beta"
    assert body["version"] == main.VERSION


def test_root_redirects_to_static_index(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/static/index.html"


# ---------------------------------------------------------------------------
# Search + cache headers
# ---------------------------------------------------------------------------
def test_search_returns_model_and_cache_headers(client, monkeypatch):
    fake, calls = make_fake(result=SEARCH_RESULT)
    monkeypatch.setattr(main.scraper, "search_dramas", fake)

    first = client.get("/api/search/q/run-on")
    assert first.status_code == 200
    body = first.json()
    assert body["total"] == 1
    assert body["results"][0]["title"] == "Run On"
    assert body["results"][0]["slug"] == SLUG
    assert first.headers["x-cache"] == "MISS"
    assert "x-cache-age" in first.headers
    assert "s-maxage=300" in first.headers["cache-control"]
    assert len(calls) == 1

    second = client.get("/api/search/q/run-on")
    assert second.status_code == 200
    assert second.json()["results"][0]["slug"] == SLUG
    assert second.headers["x-cache"] == "HIT"
    assert len(calls) == 1, "second identical request must be served from cache"


def test_search_filters_and_pagination_reach_scraper(client, monkeypatch):
    fake, calls = make_fake(result=SEARCH_RESULT)
    monkeypatch.setattr(main.scraper, "search_dramas", fake)

    response = client.get(
        "/api/search/q/run-on",
        params={"page": 2, "limit": 5, "genre_id": 7, "year_from": 2020, "sort": "rating"},
    )
    assert response.status_code == 200
    assert len(calls) == 1
    args, kwargs = calls[0]
    passed = list(args) + list(kwargs.values())
    assert "run-on" in passed or any("run-on" in str(value) for value in passed)
    # Filters travel as a dict containing only the params that were set.
    filter_dicts = [value for value in passed if isinstance(value, dict)]
    assert filter_dicts, "filters dict must be passed to the scraper"
    filters = filter_dicts[0]
    assert filters.get("genre_id") == 7
    assert filters.get("year_from") == 2020
    assert "country_id" not in filters


def test_search_invalid_pagination_is_400_envelope(client, monkeypatch):
    fake, calls = make_fake(result=SEARCH_RESULT)
    monkeypatch.setattr(main.scraper, "search_dramas", fake)

    response = client.get("/api/search/q/run-on", params={"page": 0})
    assert response.status_code == 400
    assert_envelope(response.json(), 400)
    assert calls == [], "invalid input must not reach the scraper"


# ---------------------------------------------------------------------------
# Validation / error envelope
# ---------------------------------------------------------------------------
def test_invalid_slug_is_400_envelope_without_upstream_call(client, monkeypatch):
    fake, calls = make_fake(result={"title": "Run On"})
    monkeypatch.setattr(main.scraper, "get_drama_details", fake)

    response = client.get("/api/id/not-a-valid-slug!")
    assert response.status_code == 400
    assert_envelope(response.json(), 400)
    assert calls == []


def test_scraper_error_is_mapped_to_envelope(client, monkeypatch):
    fake, _calls = make_fake(
        exc=ScraperError(
            404, "not_found", "The requested resource was not found on MyDramaList."
        )
    )
    monkeypatch.setattr(main.scraper, "get_drama_details", fake)

    response = client.get(f"/api/id/{SLUG}")
    assert response.status_code == 404
    body = response.json()
    assert_envelope(body, 404)
    assert "not found" in body["description"]


def test_unexpected_error_is_500_envelope_without_leak(client, monkeypatch):
    fake, _calls = make_fake(exc=RuntimeError("boom-secret-internal-detail"))
    monkeypatch.setattr(main.scraper, "get_drama_details", fake)

    response = client.get(f"/api/id/{SLUG}")
    assert response.status_code == 500
    body = response.json()
    assert_envelope(body, 500)
    assert body["description"] == "Internal server error"
    assert "boom-secret-internal-detail" not in response.text


def test_unknown_route_is_envelope(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert_envelope(response.json(), 404)


# ---------------------------------------------------------------------------
# Episodes: /all must not be shadowed by /{episode_number}
# ---------------------------------------------------------------------------
def test_episodes_all_route_not_shadowed(client, monkeypatch):
    all_fake, all_calls = make_fake(
        result={"episodes": [{"episode_number": "1", "title": "Run On Episode 1"}], "total": 1}
    )
    one_fake, one_calls = make_fake(
        result={"episode_number": "1", "title": "Run On Episode 1"}
    )
    monkeypatch.setattr(main.scraper, "get_drama_episodes_all", all_fake)
    monkeypatch.setattr(main.scraper, "get_episode_details", one_fake)

    response = client.get(f"/api/id/{SLUG}/episodes/all", params={"from": 1, "to": 2})
    assert response.status_code == 200
    assert len(all_calls) == 1
    assert one_calls == [], "/episodes/all must not hit the single-episode route"
    args, kwargs = all_calls[0]
    passed = list(args) + list(kwargs.values())
    assert SLUG in passed
    assert 1 in passed and 2 in passed, "from/to must reach the scraper"

    single = client.get(f"/api/id/{SLUG}/episodes/2")
    assert single.status_code == 200
    assert len(one_calls) == 1


# ---------------------------------------------------------------------------
# New discovery / people-search endpoints
# ---------------------------------------------------------------------------
def test_people_search_endpoint(client, monkeypatch):
    fake, calls = make_fake(
        result={
            "results": [
                {
                    "name": "Song Kang",
                    "slug": "14472-song-kang",
                    "image": "https://i.mydramalist.com/song-kang_5m.jpg",
                    "url": "https://mydramalist.com/people/14472-song-kang",
                }
            ],
            "total": 1,
        }
    )
    monkeypatch.setattr(main.scraper, "search_people", fake)

    response = client.get("/api/search/people/song-kang")
    assert response.status_code == 200
    assert len(calls) == 1
    assert response.headers["x-cache"] == "MISS"


def test_discovery_endpoints_respond(client, monkeypatch):
    top_fake, top_calls = make_fake(
        result={"results": [{"title": "Run On", "slug": SLUG}], "total": 1}
    )
    birthdays_fake, birthdays_calls = make_fake(
        result={"results": [{"name": "Li Yu Jie", "slug": "15843-li-yu-jie"}], "total": 1}
    )
    news_fake, news_calls = make_fake(
        result={
            "results": [
                {
                    "title": "Run On Season Two Announced",
                    "url": "https://mydramalist.com/article/12345-run-on-season-two",
                }
            ],
            "total": 1,
        }
    )
    monkeypatch.setattr(main.scraper, "get_top_airing", top_fake)
    monkeypatch.setattr(main.scraper, "get_birthdays", birthdays_fake)
    monkeypatch.setattr(main.scraper, "get_news", news_fake)

    for path, calls in (
        ("/api/top-airing", top_calls),
        ("/api/birthdays", birthdays_calls),
        ("/api/news", news_calls),
    ):
        response = client.get(path, params={"limit": 5})
        assert response.status_code == 200, path
        assert len(calls) == 1, path
        assert response.headers["x-cache"] == "MISS", path


# ---------------------------------------------------------------------------
# API key guard
# ---------------------------------------------------------------------------
def test_api_key_guard(client, monkeypatch):
    fake, calls = make_fake(result=SEARCH_RESULT)
    monkeypatch.setattr(main.scraper, "search_dramas", fake)
    monkeypatch.setattr(main, "API_KEY", "test-key")

    denied = client.get("/api/search/q/run-on")
    assert denied.status_code == 401
    assert_envelope(denied.json(), 401)
    assert calls == []

    wrong = client.get("/api/search/q/run-on", headers={"x-api-key": "wrong-key"})
    assert wrong.status_code == 401
    assert calls == []

    allowed = client.get("/api/search/q/run-on", headers={"x-api-key": "test-key"})
    assert allowed.status_code == 200
    assert len(calls) == 1
    assert "private" in allowed.headers["cache-control"]

    # Health stays open even with a key configured.
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["version"] == "1.2.0-beta"
