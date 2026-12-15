"""Parser tests over synthetic HTML fixtures (no network).

Legacy field names/shapes are asserted exactly; typed variants are asserted
flexibly (``"2020"`` or ``2020``, ``"8.5"`` or ``8.5``) because the beta
parsers may keep the legacy string, convert it, or expose both.
"""

import inspect
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures as fx  # noqa: E402
import scraper  # noqa: E402
from errors import ScraperError  # noqa: E402

BASE_URL = "https://mydramalist.com"
SLUG = "58651-run-on"


def soup(html):
    return BeautifulSoup(html, "html.parser")


def call_parser(func, html, **candidates):
    """Call a ``parse_*`` function with a soup, filling any extra named
    parameters (slug, url, limit, ...) from ``candidates`` when the parser
    declares them. Keeps tests valid whether a parser is soup-only or also
    takes identifying context."""
    candidates.setdefault("base_url", BASE_URL)
    candidates.setdefault("url", f"{BASE_URL}/{SLUG}")
    candidates.setdefault("slug", SLUG)
    candidates.setdefault("limit", 20)
    params = inspect.signature(func).parameters
    kwargs = {
        name: value
        for name, value in candidates.items()
        if name in params and name != "soup"
    }
    return func(soup(html), **kwargs)


def as_items(parsed, *keys):
    """Normalise a parser result to its item list."""
    if isinstance(parsed, list):
        return parsed
    assert isinstance(parsed, dict), f"unexpected parser result: {parsed!r}"
    for key in keys:
        if isinstance(parsed.get(key), list):
            return parsed[key]
    raise AssertionError(f"none of {keys} is a list in {parsed!r}")


def assert_numberish(value, expected):
    """Accept the legacy string form or the typed numeric form."""
    assert value in (expected, str(expected)), f"{value!r} != {expected!r}"


def assert_typed_id(item, expected):
    for key in ("id", "drama_id", "people_id", "person_id"):
        if key in item and item[key] not in ("", None):
            assert_numberish(item[key], expected)
            return


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
def test_parse_search_results_legacy_and_typed_fields():
    parsed = call_parser(scraper.parse_search_results, fx.SEARCH_HTML)
    results = as_items(parsed, "results", "dramas", "items")
    by_slug = {item.get("slug"): item for item in results}

    assert SLUG in by_slug
    run_on = by_slug[SLUG]
    assert run_on["title"] == "Run On"
    assert_numberish(run_on.get("year_int", run_on.get("year")), 2020)
    assert_numberish(run_on.get("rating_float", run_on.get("rating")), 8.5)
    assert "run-on" in run_on["image"]
    assert run_on["url"].endswith(f"/{SLUG}")
    assert_typed_id(run_on, 58651)
    if isinstance(parsed, dict) and "total" in parsed:
        assert parsed["total"] == len(results)


def test_parse_search_results_filters_article_links():
    parsed = call_parser(scraper.parse_search_results, fx.SEARCH_HTML)
    results = as_items(parsed, "results", "dramas", "items")
    assert all("/article/" not in (item.get("url") or "") for item in results)
    assert all(item.get("title") != "Run On News" for item in results)


def test_parse_search_results_keeps_item_without_year():
    parsed = call_parser(scraper.parse_search_results, fx.SEARCH_HTML)
    results = as_items(parsed, "results", "dramas", "items")
    mystery = [item for item in results if item.get("slug") == "99999-mystery-drama"]
    assert len(mystery) == 1, "a drama with no year must not be dropped"
    assert mystery[0].get("year") in ("", None, 0)
    assert mystery[0].get("year_int") in ("", None, 0) if "year_int" in mystery[0] else True


def test_parse_search_empty_container_returns_empty():
    parsed = call_parser(scraper.parse_search_results, fx.SEARCH_EMPTY_HTML)
    assert as_items(parsed, "results", "dramas", "items") == []


def test_parse_search_missing_container_raises():
    with pytest.raises(ScraperError) as excinfo:
        call_parser(scraper.parse_search_results, fx.SEARCH_MISSING_CONTAINER_HTML)
    assert excinfo.value.status_code in (500, 502, 503)


def test_parse_people_search():
    parsed = call_parser(scraper.parse_people_search, fx.PEOPLE_SEARCH_HTML)
    people = as_items(parsed, "results", "people", "items")
    assert len(people) == 2
    song_kang = people[0]
    assert song_kang["name"] == "Song Kang" if "name" in song_kang else song_kang["title"] == "Song Kang"
    assert "14472" in str(song_kang.get("slug") or song_kang.get("id") or song_kang.get("url"))
    assert "/people/14472-song-kang" in (song_kang.get("url") or "/people/14472-song-kang")
    assert_typed_id(song_kang, 14472)
    # Nationality / age survive in some field, typed or legacy.
    blob = str(song_kang)
    assert "South Korean" in blob
    assert "32" in blob


# ---------------------------------------------------------------------------
# Drama details + canonical verification
# ---------------------------------------------------------------------------
def test_parse_drama_details():
    details = call_parser(scraper.parse_drama_details, fx.DRAMA_DETAILS_HTML)
    assert isinstance(details, dict)
    assert details["title"] == "Run On"
    assert "former track star" in details["synopsis"]
    assert "Edit Translation" not in details["synopsis"]
    assert details["genres"] == ["Romance", "Drama"]
    assert "Athlete Male Lead" in details["tags"]
    assert "(Vote tags)" not in details["tags"]
    assert details["country"] == "South Korea"
    assert_numberish(details.get("episodes_int", details.get("episodes")), 16)
    assert "JTBC" in str(details)
    assert_numberish(details.get("rating_float", details.get("rating")), 8.5)
    # Director / screenwriter are captured somewhere in the payload.
    blob = str(details)
    assert "Lee Jae Hoon" in blob
    assert "Park Shi Hyun" in blob
    # Statistics sidebar.
    assert "8.5" in str(details.get("score_details", details.get("score", "8.5")))
    assert "54,321" in blob or "54321" in blob


def test_verify_canonical_accepts_matching_drama():
    result = scraper.verify_canonical(
        soup(fx.DRAMA_DETAILS_HTML), f"{BASE_URL}/{SLUG}", "58651", kind="drama"
    )
    assert result in (None, True)


def test_verify_canonical_rejects_mismatched_drama():
    with pytest.raises(ScraperError) as excinfo:
        scraper.verify_canonical(
            soup(fx.DRAMA_DETAILS_MISMATCH_HTML),
            f"{BASE_URL}/99999-other-drama",
            "58651",
            kind="drama",
        )
    assert excinfo.value.status_code == 404


def test_verify_canonical_accepts_matching_person():
    result = scraper.verify_canonical(
        soup(fx.PERSON_HTML),
        f"{BASE_URL}/people/14472-song-kang",
        "14472",
        kind="people",
    )
    assert result in (None, True)


# ---------------------------------------------------------------------------
# Cast / episodes / calendar
# ---------------------------------------------------------------------------
def test_parse_cast():
    parsed = call_parser(scraper.parse_cast, fx.CAST_HTML)
    cast = parsed["cast"] if isinstance(parsed, dict) and "cast" in parsed else parsed
    assert isinstance(cast, dict)
    main_role = cast["Main Role"]
    assert [member["name"] for member in main_role] == ["Im Si Wan", "Shin Se Kyung"]
    assert main_role[0]["character"] == "Ki Seon Gyeom"
    assert "/people/30001-im-si-wan" in main_role[0]["profile_url"]
    assert cast["Director"][0]["name"] == "Lee Jae Hoon"
    if isinstance(parsed, dict) and "total" in parsed:
        assert parsed["total"] == 3


def test_parse_episodes():
    parsed = call_parser(scraper.parse_episodes, fx.EPISODES_HTML)
    episodes = as_items(parsed, "episodes", "results", "items")
    assert len(episodes) == 2
    assert_numberish(episodes[0]["episode_number"], 1)
    assert_numberish(episodes[1]["episode_number"], 2)
    assert "Episode 1" in episodes[0]["title"]
    assert episodes[0]["air_date"] == "Dec 16, 2020"


def test_parse_calendar():
    parsed = call_parser(scraper.parse_calendar, fx.CALENDAR_HTML)
    days = parsed["days"] if isinstance(parsed, dict) and "days" in parsed else parsed
    assert isinstance(days, dict)
    monday = days["Monday"]
    assert len(monday) == 1
    assert monday[0]["title"] == "Run On"
    assert monday[0]["slug"] == SLUG
    assert "Episode 3" in str(monday[0]) or monday[0].get("episode_number") in (3, "3")
    assert monday[0]["url"].endswith(f"/{SLUG}")
    assert days["Tuesday"] == []
    assert days["Wednesday"][0]["title"] == "My Demon"
    if isinstance(parsed, dict) and "total" in parsed:
        assert parsed["total"] == 2


# ---------------------------------------------------------------------------
# Homepage discovery parsers
# ---------------------------------------------------------------------------
def test_parse_top_airing():
    parsed = call_parser(scraper.parse_top_airing, fx.HOMEPAGE_HTML)
    items = as_items(parsed, "results", "top_airing", "dramas", "items")
    assert len(items) == 2
    assert items[0]["title"] == "Run On"
    assert items[0]["slug"] == SLUG
    assert_numberish(items[0].get("rating_float", items[0].get("rating")), 8.5)
    # Watchers survive, legacy string or typed int.
    blob = str(items[0])
    assert "54,321" in blob or "54321" in blob
    assert_typed_id(items[0], 58651)


def test_parse_birthdays():
    parsed = call_parser(scraper.parse_birthdays, fx.HOMEPAGE_HTML)
    people = as_items(parsed, "results", "birthdays", "people", "items")
    assert len(people) == 2
    first = people[0]
    name = first.get("name") or first.get("title")
    assert name == "Li Yu Jie"
    assert "15843" in str(first.get("slug") or first.get("id") or first.get("url"))
    blob = str(first)
    assert "Chinese" in blob
    assert "38" in blob
    if "age" in first and first["age"] not in ("", None):
        assert_numberish(first["age"], 38)


def test_parse_news():
    parsed = call_parser(scraper.parse_news, fx.HOMEPAGE_HTML)
    articles = as_items(parsed, "results", "news", "articles", "items")
    assert len(articles) == 2
    assert articles[0]["title"] == "Run On Season Two Announced"
    assert "/article/12345-run-on-season-two" in articles[0]["url"]
    assert "Dec 15, 2026" in str(articles[0])
