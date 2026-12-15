"""MyDramaList scraper for the FastAPI service.

Complete rewrite of the original single-file scraper, backwards compatible in
its public method names and legacy (string) response fields, with typed
``*_value`` companions added alongside them.

Design notes
------------
* All upstream HTTP goes through :class:`RateLimiter` (bounded concurrency +
  a minimum interval between request *starts*) and ``_fetch`` (retries with
  jittered exponential backoff, ``Retry-After`` honoured, status mapping via
  ``errors.upstream_error``).
* Parsing lives in module-level ``parse_*`` functions so fixture tests can
  feed saved HTML through BeautifulSoup without any network.  A page that
  lacks the expected main container *and* lacks a "no results"-style marker
  raises ``ScraperError(502, "upstream_changed", ...)`` instead of silently
  returning an empty payload; a genuinely empty page (container present, zero
  items, or an explicit no-results marker) returns empty.
* Selectors marked "unverified" in docstrings were written defensively from
  the rendered homepage / known MDL markup patterns and could not be checked
  against live HTML for that specific page type; each has fallbacks and
  degrades to ``None``/empty rather than raising.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.errors import RequestsError

from errors import ScraperError, upstream_error
from validation import (
    slug_id,
    validate_episode_number,
    validate_list_id,
    validate_page_limit,
    validate_people_id,
    validate_seasonal,
    validate_slug,
    validate_user_id,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://mydramalist.com"

# One consistent user agent, matching the curl_cffi impersonation profile
# (chrome110).  The old code defined Chrome/91 headers but never passed them,
# so the wire identity and the declared identity disagreed.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

_RETRYABLE_STATUSES = (429, 502, 503, 504)
_MAX_ATTEMPTS = 3
_RETRY_AFTER_CAP = 30.0

# Text fragments MDL uses when a listing is legitimately empty.  Presence of
# one of these means "empty result", absence plus a missing container means
# "the upstream markup changed under us".
_NO_RESULTS_MARKERS = (
    "no results",
    "no dramas found",
    "no people found",
    "no titles found",
    "nothing found",
    "no reviews",
    "no recommendations",
    "no episodes",
    "no photos",
    "no lists found",
    "no entries",
    "not found any",
)



from parsers import (
    _env_float,
    _env_int,
    _full_size_image,
    _has_next_page,
    _id_from_slug,
    _now_iso,
    _page_limit,
    _to_year,
    _validated,
    parse_birthdays,
    parse_calendar,
    parse_cast,
    parse_drama_details,
    parse_drama_list,
    parse_episode_detail,
    parse_episodes,
    parse_news,
    parse_people_search,
    parse_person,
    parse_person_photos,
    parse_recommendations_page,
    parse_reviews,
    parse_search_results,
    parse_seasonal,
    parse_top_airing,
    parse_user_drama_list,
)

# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

class RateLimiter:
    """Shared upstream gate: bounded concurrency + minimum start interval.

    ``MDL_MAX_CONCURRENT`` (default 4) caps simultaneous upstream requests;
    ``MDL_MIN_INTERVAL_SECONDS`` (default 0.34) is the minimum gap between
    request *starts*, enforced with a lock and a monotonic clock so bursts
    released by the semaphore still leave politely spaced.

    Usage::

        async with limiter:
            response = await session.get(...)
    """

    def __init__(
        self,
        max_concurrent: Optional[int] = None,
        min_interval: Optional[float] = None,
    ) -> None:
        if max_concurrent is None:
            max_concurrent = _env_int("MDL_MAX_CONCURRENT", 4)
        if min_interval is None:
            min_interval = _env_float("MDL_MIN_INTERVAL_SECONDS", 0.34)
        self.max_concurrent = max(1, int(max_concurrent))
        self.min_interval = max(0.0, float(min_interval))
        self._semaphore = asyncio.Semaphore(self.max_concurrent)
        self._interval_lock = asyncio.Lock()
        self._last_start = 0.0

    async def acquire(self) -> None:
        await self._semaphore.acquire()
        try:
            async with self._interval_lock:
                if self.min_interval > 0 and self._last_start > 0:
                    wait = self._last_start + self.min_interval - time.monotonic()
                    if wait > 0:
                        await asyncio.sleep(wait)
                self._last_start = time.monotonic()
        except BaseException:
            self._semaphore.release()
            raise

    def release(self) -> None:
        self._semaphore.release()

    async def __aenter__(self) -> "RateLimiter":
        await self.acquire()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


# ---------------------------------------------------------------------------
# Canonical verification
# ---------------------------------------------------------------------------

def _canonical_url(soup: BeautifulSoup, final_url: str) -> str:
    link = soup.select_one("link[rel='canonical']")
    if link is not None and (link.get("href") or "").strip():
        return str(link.get("href")).strip()
    meta = soup.select_one("meta[property='og:url']")
    if meta is not None and (meta.get("content") or "").strip():
        return str(meta.get("content")).strip()
    return (final_url or "").strip()


def _verify_canonical(
    soup: BeautifulSoup,
    final_url: str,
    expected_id: Any,
    kind: str,
) -> None:
    """Guard against MDL's bad-slug behaviour (HTTP 200, wrong title).

    MDL answers some invalid slugs with a *different* title's page instead of
    a 404, so the numeric id in the canonical / og:url / final URL must match
    the requested id:

    * ``drama``     -- ``/{id}-...``
    * ``people``    -- ``/people/{id}-...``
    * ``list``      -- ``/list/{id}`` (exact string compare)
    * ``dramalist`` -- ``/dramalist/{user}``; a non-numeric requested user id
      must match the path segment case-insensitively when present, numeric
      ids accept (MDL redirects them to the username).

    No canonical information at all -> accept (never false-404).  A canonical
    that points somewhere structurally different (e.g. redirected home) is a
    mismatch.
    """
    canonical = _canonical_url(soup, final_url)
    if not canonical:
        return
    path = urlparse(canonical).path.strip("/")
    segments = path.split("/") if path else []
    expected = str(expected_id).strip()

    def mismatch() -> ScraperError:
        return ScraperError(
            404,
            "not_found",
            "The MyDramaList page returned does not match the requested "
            "%s (%s)." % (kind, expected),
        )

    if kind == "dramalist":
        if expected.isdigit():
            return  # numeric user ids redirect to usernames; accept
        if len(segments) >= 2 and segments[0] == "dramalist":
            if segments[1].lower() != expected.lower():
                raise mismatch()
            return
        if segments:
            raise mismatch()
        return

    if kind == "list":
        if len(segments) >= 2 and segments[0] == "list":
            if segments[1] != expected:
                raise mismatch()
            return
        raise mismatch()

    if kind == "people":
        segment = segments[1] if len(segments) >= 2 and segments[0] == "people" else ""
    else:  # drama (default)
        segment = segments[0] if segments else ""

    match = re.match(r"^(\d+)(?:-|$)", segment)
    if not match:
        raise mismatch()
    actual = match.group(1)
    expected_digits = re.match(r"^(\d+)", expected)
    if expected_digits:
        if int(actual) != int(expected_digits.group(1)):
            raise mismatch()
    elif actual != expected:
        raise mismatch()


# Public alias (tests / external callers).
verify_canonical = _verify_canonical


# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------

def _raise_upstream(status_code: int, url: str) -> None:
    """Map an HTTP status via errors.upstream_error and raise it.

    Tolerates the sibling module's exact arity (status) or (status, url);
    if it returns an exception instance we raise that, otherwise we raise a
    ScraperError carrying the status.
    """
    # MyDramaList answers an unknown drama/people/list id with HTTP 500
    # (verified live 2026-12-15), not 404. Map that specific case to a
    # proper 404; a 500 anywhere else stays an upstream error.
    if status_code == 500:
        path = urlparse(url).path.strip("/")
        if re.match(r"^(\d+-|people/\d+|list/)", path):
            raise ScraperError(
                404,
                "not_found",
                "The requested resource was not found on MyDramaList.",
            )
    result: Any = None
    last_type_error: Optional[TypeError] = None
    for args in ((status_code,), (status_code, url)):
        try:
            result = upstream_error(*args)
            last_type_error = None
            break
        except TypeError as exc:  # wrong arity; try the next shape
            last_type_error = exc
            continue
    if isinstance(result, BaseException):
        raise result
    if last_type_error is not None:
        logger.error("upstream_error signature not recognised: %s", last_type_error)
    raise ScraperError(
        status_code,
        "upstream_error",
        "MyDramaList returned HTTP %d for %s." % (status_code, url),
    )


class MyDramaListScraper:
    """Async MyDramaList scraper (backwards-compatible public API)."""

    def __init__(self, limiter: Optional[RateLimiter] = None) -> None:
        self.base_url = BASE_URL
        self.headers = dict(DEFAULT_HEADERS)
        self._session: Optional[AsyncSession] = None
        self._session_lock = asyncio.Lock()
        self.limiter = limiter if limiter is not None else RateLimiter()
        # Kept for backwards compatibility; detail fetches now also pass
        # through the shared limiter inside _fetch.
        self._episode_semaphore = asyncio.Semaphore(self.limiter.max_concurrent)

    # -- session lifecycle -------------------------------------------------

    async def _get_session(self) -> AsyncSession:
        if self._session is None:
            async with self._session_lock:
                if self._session is None:
                    self._session = AsyncSession(impersonate="chrome110")
        return self._session

    async def close(self) -> None:
        async with self._session_lock:
            if self._session is not None:
                await self._session.close()
                self._session = None

    @staticmethod
    def _full_size_image(url: str) -> str:
        return _full_size_image(url)

    # -- fetching ----------------------------------------------------------

    @staticmethod
    def _retry_after_seconds(response: Any) -> Optional[float]:
        headers = getattr(response, "headers", None) or {}
        value = None
        try:
            value = headers.get("Retry-After") or headers.get("retry-after")
        except AttributeError:
            value = None
        if value is None:
            return None
        try:
            return min(_RETRY_AFTER_CAP, max(0.0, float(value)))
        except (TypeError, ValueError):
            return None  # HTTP-date form: fall back to exponential backoff

    @staticmethod
    def _backoff_delay(attempt: int, retry_after: Optional[float]) -> float:
        if retry_after is not None:
            return retry_after
        return 0.5 * (2 ** (attempt - 1)) + random.uniform(0, 0.5)

    async def _fetch(self, url: str) -> Tuple[BeautifulSoup, str]:
        """GET ``url`` -> (soup, final_url) with retries + rate limiting.

        Retries (max 3 attempts) on 429/502/503/504 and network errors with
        jittered exponential backoff, honouring ``Retry-After`` (capped at
        30s).  404 raises immediately.  Private resources are detected ONLY
        from a ``.alert-danger`` element whose text contains 'private' —
        never from whole-page text, which false-positives on synopses and
        reviews that merely mention the word.
        """
        timeout = _env_float("MDL_UPSTREAM_TIMEOUT", 10.0)
        last_error: Optional[BaseException] = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                session = await self._get_session()
                async with self.limiter:
                    response = await session.get(
                        url, headers=self.headers, timeout=timeout
                    )
                status = int(getattr(response, "status_code", 0) or 0)
                final_url = str(getattr(response, "url", "") or url)
                content = getattr(response, "content", b"") or b""
                soup = BeautifulSoup(content, "html.parser")

                if status in _RETRYABLE_STATUSES and attempt < _MAX_ATTEMPTS:
                    delay = self._backoff_delay(
                        attempt, self._retry_after_seconds(response)
                    )
                    logger.warning(
                        "Retrying %s (attempt %d/%d) after %.2fs — HTTP %d",
                        url, attempt, _MAX_ATTEMPTS, delay, status,
                    )
                    await asyncio.sleep(delay)
                    continue

                alert = soup.select_one(".alert-danger")
                if alert is not None and "private" in alert.get_text().lower():
                    raise ScraperError(
                        400,
                        "private_resource",
                        "This resource is private and cannot be accessed.",
                    )

                if status == 404:
                    _raise_upstream(404, url)
                if status < 200 or status >= 300:
                    _raise_upstream(status or 502, url)
                return soup, final_url
            except ScraperError:
                raise
            except asyncio.CancelledError:
                raise
            except (RequestsError, Exception) as exc:  # network / transport
                last_error = exc
                if attempt < _MAX_ATTEMPTS:
                    delay = self._backoff_delay(attempt, None)
                    logger.warning(
                        "Retrying %s (attempt %d/%d) after %.2fs — %s",
                        url, attempt, _MAX_ATTEMPTS, delay, exc,
                    )
                    await asyncio.sleep(delay)
                    continue
                logger.error("Request failed for %s: %s", url, exc)
                raise ScraperError(
                    502,
                    "upstream_unreachable",
                    "Could not reach MyDramaList: %s" % exc,
                ) from exc
        # Unreachable in practice (loop always returns or raises).
        raise ScraperError(
            502, "upstream_unreachable", "Could not reach MyDramaList: %s" % last_error
        )

    # Backwards-compatible alias (old private name, soup only).
    async def _make_request(self, url: str) -> BeautifulSoup:
        soup, _final_url = await self._fetch(url)
        return soup

    # -- search ------------------------------------------------------------

    _FILTER_PARAMS = {
        "type_id": "ty",
        "country_id": "co",
        "genre_id": "ge",
        "tag_id": "th",
        "network_id": "nt",
        "status_id": "st",
    }
    _SORT_VALUES = ("relevance", "popular", "top", "recently")
    _ORDER_VALUES = ("asc", "desc")

    async def search_dramas(
        self,
        query: str,
        page: int = 1,
        limit: int = 20,
        filters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Search titles, optionally with MDL advanced-search filters.

        ``filters`` keys: ``type_id``/``country_id``/``genre_id``/``tag_id``/
        ``network_id``/``status_id`` (mapped to ty/co/ge/th/nt/st),
        ``year_from``/``year_to`` (``re=from,to``), ``sort``
        (relevance|popular|top|recently -> so) and ``order`` (asc|desc -> or).
        Any filter present switches to ``/search?adv=titles``.  All result
        boxes are parsed and validated first, then sliced to ``limit``.
        """
        if not str(query or "").strip():
            raise ScraperError(400, "invalid_query", "Search query must not be empty.")
        page, limit = _page_limit(page, limit)

        params: Dict[str, Any] = {}
        filters = dict(filters or {})
        for key, param in self._FILTER_PARAMS.items():
            if filters.get(key) not in (None, ""):
                params[param] = filters[key]
        year_from = filters.get("year_from")
        year_to = filters.get("year_to")
        if year_from not in (None, "") or year_to not in (None, ""):
            start = _to_year(year_from) if year_from not in (None, "") else None
            end = _to_year(year_to) if year_to not in (None, "") else None
            if (year_from not in (None, "") and start is None) or (
                year_to not in (None, "") and end is None
            ):
                raise ScraperError(
                    400, "invalid_filter", "year_from/year_to must be 4-digit years."
                )
            if start is not None and end is not None and end < start:
                raise ScraperError(
                    400, "invalid_filter", "year_to must not be before year_from."
                )
            params["re"] = "%s,%s" % (
                start if start is not None else "",
                end if end is not None else "",
            )
        sort = filters.get("sort")
        if sort not in (None, ""):
            if sort not in self._SORT_VALUES:
                raise ScraperError(
                    400,
                    "invalid_filter",
                    "sort must be one of: %s." % ", ".join(self._SORT_VALUES),
                )
            params["so"] = sort
        order = filters.get("order")
        if order not in (None, ""):
            if order not in self._ORDER_VALUES:
                raise ScraperError(
                    400, "invalid_filter", "order must be 'asc' or 'desc'."
                )
            params["or"] = order

        if params:
            query_string = urlencode(
                dict([("adv", "titles"), ("q", query)] + list(params.items())
                     + [("page", page)])
            )
            search_url = "%s/search?%s" % (self.base_url, query_string)
        else:
            search_url = "%s/search?%s" % (
                self.base_url, urlencode({"q": query, "page": page})
            )

        soup, final_url = await self._fetch(search_url)
        all_results = parse_search_results(soup)
        results = all_results[:limit]
        return {
            "results": results,
            "query": query,
            "total": len(results),
            "page": page,
            "limit": limit,
            "has_next": _has_next_page(soup),
            "fetched_at": _now_iso(),
            "url": final_url or search_url,
        }

    async def search_people(
        self, query: str, page: int = 1, limit: int = 20
    ) -> Dict[str, Any]:
        """Search people via ``/search?adv=people``."""
        if not str(query or "").strip():
            raise ScraperError(400, "invalid_query", "Search query must not be empty.")
        page, limit = _page_limit(page, limit)
        search_url = "%s/search?%s" % (
            self.base_url,
            urlencode({"adv": "people", "q": query, "page": page}),
        )
        soup, final_url = await self._fetch(search_url)
        results = parse_people_search(soup)[:limit]
        return {
            "results": results,
            "query": query,
            "total": len(results),
            "page": page,
            "limit": limit,
            "has_next": _has_next_page(soup),
            "fetched_at": _now_iso(),
            "url": final_url or search_url,
        }

    async def resolve_slug(self, query: str) -> Optional[str]:
        """Search and return the first drama slug (legacy helper)."""
        results = await self.search_dramas(query)
        return results["results"][0]["slug"] if results["results"] else None

    # -- drama pages ---------------------------------------------------------

    async def get_drama_details(self, slug: str) -> Dict[str, Any]:
        """Drama/movie details by slug, canonical-verified."""
        slug = str(_validated(validate_slug(slug), slug))
        drama_url = "%s/%s" % (self.base_url, quote(slug, safe=""))
        soup, final_url = await self._fetch(drama_url)
        _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
        details = parse_drama_details(soup, slug)
        details["url"] = final_url or drama_url
        details["fetched_at"] = _now_iso()
        return details

    async def get_drama_cast(self, slug: str) -> Dict[str, Any]:
        """Cast grouped by role for ``/{slug}/cast``."""
        slug = str(_validated(validate_slug(slug), slug))
        cast_url = "%s/%s/cast" % (self.base_url, quote(slug, safe=""))
        soup, final_url = await self._fetch(cast_url)
        _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
        parsed = parse_cast(soup)
        return {
            "cast": parsed["cast"],
            "total": parsed["total"],
            "slug": slug,
            "url": final_url or cast_url,
            "fetched_at": _now_iso(),
        }

    async def get_drama_episodes(self, slug: str) -> Dict[str, Any]:
        """Episode list for ``/{slug}/episodes``."""
        slug = str(_validated(validate_slug(slug), slug))
        episodes_url = "%s/%s/episodes" % (self.base_url, quote(slug, safe=""))
        soup, final_url = await self._fetch(episodes_url)
        _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
        episodes = parse_episodes(soup)
        return {
            "episodes": episodes,
            "total": len(episodes),
            "slug": slug,
            "url": final_url or episodes_url,
            "fetched_at": _now_iso(),
        }

    async def get_episode_details(
        self, slug: str, episode_number: int
    ) -> Dict[str, Any]:
        """Single-episode details from ``/{slug}/episode/{n}``."""
        slug = str(_validated(validate_slug(slug), slug))
        episode_number = int(
            _validated(validate_episode_number(episode_number), episode_number)
        )
        episode_url = "%s/%s/episode/%d" % (
            self.base_url, quote(slug, safe=""), episode_number
        )
        soup, final_url = await self._fetch(episode_url)
        _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
        data = parse_episode_detail(soup, slug, episode_number)
        data["slug"] = slug
        data["url"] = final_url or episode_url
        data["fetched_at"] = _now_iso()
        return data

    async def get_drama_episodes_all(
        self,
        slug: str,
        ep_from: Optional[int] = None,
        ep_to: Optional[int] = None,
        deadline_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Episode list enriched with per-episode detail pages.

        Optional inclusive range (span capped at 100 when both ends are
        given).  Detail pages are fetched concurrently behind a semaphore
        (the shared limiter additionally spaces upstream starts; no sleeps
        are held inside the semaphore).  A per-episode failure yields an
        ``error`` field with empty detail fields instead of failing the
        whole request.  The whole enrichment runs against a deadline
        (``MDL_EPISODES_ALL_DEADLINE``, default 25s): on expiry, completed
        episodes are returned and the rest are marked
        ``error="deadline_exceeded"`` with ``partial=True``.
        """
        slug = str(_validated(validate_slug(slug), slug))
        if ep_from is not None:
            ep_from = int(_validated(validate_episode_number(ep_from), ep_from))
            if ep_from < 1:
                raise ScraperError(400, "invalid_range", "ep_from must be >= 1.")
        if ep_to is not None:
            ep_to = int(_validated(validate_episode_number(ep_to), ep_to))
            if ep_to < 1:
                raise ScraperError(400, "invalid_range", "ep_to must be >= 1.")
        if ep_from is not None and ep_to is not None:
            if ep_to < ep_from:
                raise ScraperError(
                    400, "invalid_range", "ep_to must not be before ep_from."
                )
            if ep_to - ep_from + 1 > 100:
                raise ScraperError(
                    400, "invalid_range", "Episode range span must not exceed 100."
                )
        if deadline_seconds is None:
            deadline_seconds = _env_float("MDL_EPISODES_ALL_DEADLINE", 25.0)
        deadline_seconds = max(0.1, float(deadline_seconds))

        base = await self.get_drama_episodes(slug)
        episodes = [
            dict(episode)
            for episode in base["episodes"]
            if episode.get("episode_number_value") is not None
            and (ep_from is None or episode["episode_number_value"] >= ep_from)
            and (ep_to is None or episode["episode_number_value"] <= ep_to)
        ]
        for episode in episodes:
            episode.setdefault("description", "")
            episode.setdefault("image", "")
            episode.setdefault("rating", "")
            episode.setdefault("rating_value", None)
            episode.setdefault("season", "")
            episode.setdefault("season_value", None)
            episode["error"] = None

        if not episodes:
            return {
                "episodes": [],
                "total": 0,
                "partial": False,
                "slug": slug,
                "url": base["url"],
                "fetched_at": _now_iso(),
            }

        semaphore = asyncio.Semaphore(self.limiter.max_concurrent)

        async def fetch_detail(episode: Dict[str, Any]) -> Dict[str, Any]:
            async with semaphore:
                try:
                    detail = await self.get_episode_details(
                        slug, int(episode["episode_number_value"])
                    )
                except ScraperError as exc:
                    episode["error"] = exc.error_type
                    return episode
                except Exception as exc:  # never sink the batch
                    logger.error(
                        "Error fetching detail for episode %s: %s",
                        episode.get("episode_number"), exc,
                    )
                    episode["error"] = "fetch_failed"
                    return episode
            episode["description"] = detail.get("description", "")
            episode["image"] = detail.get("image", "")
            episode["rating"] = detail.get("rating", "")
            episode["rating_value"] = detail.get("rating_value")
            episode["season"] = detail.get("season", "")
            episode["season_value"] = detail.get("season_value")
            if not episode.get("air_date") and detail.get("air_date"):
                episode["air_date"] = detail["air_date"]
            episode["error"] = None
            return episode

        tasks = [asyncio.ensure_future(fetch_detail(ep)) for ep in episodes]
        partial = False
        try:
            _done, pending = await asyncio.wait_for(
                asyncio.wait(tasks), timeout=deadline_seconds
            )
        except asyncio.TimeoutError:
            pending = {task for task in tasks if not task.done()}
        except asyncio.CancelledError:
            for task in tasks:
                task.cancel()
            raise
        if pending:
            partial = True
            for task in pending:
                task.cancel()
            # Let cancellations settle without propagating them.
            await asyncio.gather(*pending, return_exceptions=True)
            for episode, task in zip(episodes, tasks):
                if task in pending:
                    episode["error"] = "deadline_exceeded"
        # Surface unexpected task failures as per-episode errors.
        for episode, task in zip(episodes, tasks):
            if task.done() and not task.cancelled():
                exc = task.exception()
                if exc is not None and episode.get("error") is None:
                    logger.error(
                        "Error fetching detail for episode %s: %s",
                        episode.get("episode_number"), exc,
                    )
                    episode["error"] = "fetch_failed"

        return {
            "episodes": episodes,
            "total": len(episodes),
            "partial": partial,
            "slug": slug,
            "url": base["url"],
            "fetched_at": _now_iso(),
        }

    async def get_drama_reviews(
        self, slug: str, page: int = 1, limit: int = 10
    ) -> Dict[str, Any]:
        """Reviews for ``/{slug}/reviews?page=N`` (sub-scores when present)."""
        slug = str(_validated(validate_slug(slug), slug))
        page, limit = _page_limit(page, limit)
        reviews_url = "%s/%s/reviews?page=%d" % (
            self.base_url, quote(slug, safe=""), page
        )
        soup, final_url = await self._fetch(reviews_url)
        _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
        reviews = parse_reviews(soup)[:limit]
        return {
            "reviews": reviews,
            "total": len(reviews),
            "page": page,
            "limit": limit,
            "has_next": _has_next_page(soup),
            "slug": slug,
            "url": final_url or reviews_url,
            "fetched_at": _now_iso(),
        }

    async def get_drama_recommendations(
        self,
        slug: str,
        max_pages: int = 5,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Recommendations from ``/{slug}/recs``, sequential pages.

        ``max_pages`` is capped to 1..10; paging stops when MDL offers no
        next page.  The shared limiter spaces requests — no extra sleeps.
        """
        slug = str(_validated(validate_slug(slug), slug))
        max_pages = min(10, max(1, int(max_pages)))
        if limit is not None:
            limit = max(1, int(limit))
        base_rec_url = "%s/%s/recs" % (self.base_url, quote(slug, safe=""))

        all_recommendations: List[Dict[str, Any]] = []
        pages_fetched = 0
        for page in range(1, max_pages + 1):
            rec_url = base_rec_url if page == 1 else "%s?page=%d" % (base_rec_url, page)
            soup, final_url = await self._fetch(rec_url)
            if page == 1:
                _verify_canonical(soup, final_url, _id_from_slug(slug), "drama")
            page_items, has_next = parse_recommendations_page(soup)
            pages_fetched = page
            if not page_items:
                break
            all_recommendations.extend(page_items)
            if limit is not None and len(all_recommendations) >= limit:
                break
            if not has_next:
                break

        if limit is not None:
            all_recommendations = all_recommendations[:limit]
        return {
            "recommendations": all_recommendations,
            "total": len(all_recommendations),
            "slug": slug,
            "url": base_rec_url,
            "pages_fetched": pages_fetched,
            "fetched_at": _now_iso(),
        }


    # -- people --------------------------------------------------------------

    async def get_person_details(self, people_id: Any) -> Dict[str, Any]:
        """Person profile by id (``12345`` or ``12345-name``), verified."""
        people_id = str(_validated(validate_people_id(people_id), people_id))
        person_url = "%s/people/%s" % (self.base_url, quote(people_id, safe=""))
        soup, final_url = await self._fetch(person_url)
        _verify_canonical(soup, final_url, _id_from_slug(people_id) or people_id, "people")
        data = parse_person(soup, people_id)
        data["url"] = final_url or person_url
        data["fetched_at"] = _now_iso()
        return data

    async def get_person_photos(
        self, people_id: Any, limit: int = 12
    ) -> Dict[str, Any]:
        """Photo gallery (full-size URLs) for ``/people/{id}/photos``."""
        people_id = str(_validated(validate_people_id(people_id), people_id))
        limit = min(100, max(1, int(limit)))
        photos_url = "%s/people/%s/photos" % (
            self.base_url, quote(people_id, safe="")
        )
        soup, final_url = await self._fetch(photos_url)
        _verify_canonical(soup, final_url, _id_from_slug(people_id) or people_id, "people")
        data = parse_person_photos(soup, people_id, limit)
        data["limit"] = limit
        data["url"] = final_url or photos_url
        data["fetched_at"] = _now_iso()
        return data

    # -- seasonal / lists ------------------------------------------------------

    async def get_seasonal_dramas(
        self, year: int, quarter: int, page: int = 1, limit: int = 20
    ) -> Dict[str, Any]:
        """Seasonal chart via ``/shows/top?year=&season=&page=``."""
        result = validate_seasonal(year, quarter)
        season: Optional[str] = None
        if isinstance(result, (tuple, list)) and len(result) == 2:
            year = int(result[0])
            if isinstance(result[1], str) and result[1]:
                season = result[1]
            else:
                quarter = int(result[1])
        elif isinstance(result, str) and result:
            season = result
        page, limit = _page_limit(page, limit)
        if season is None:
            season = {1: "winter", 2: "spring", 3: "summer", 4: "fall"}.get(
                int(quarter), "winter"
            )
        seasonal_url = "%s/shows/top?%s" % (
            self.base_url,
            urlencode({"year": int(year), "season": season, "page": page}),
        )
        soup, final_url = await self._fetch(seasonal_url)
        dramas = parse_seasonal(soup)[:limit]
        return {
            "dramas": dramas,
            "total": len(dramas),
            "year": int(year),
            "quarter": int(quarter),
            "season": season,
            "page": page,
            "limit": limit,
            "has_next": _has_next_page(soup),
            "url": final_url or seasonal_url,
            "fetched_at": _now_iso(),
        }

    async def get_drama_list(
        self, list_id: Any, page: int = 1, limit: int = 100
    ) -> Dict[str, Any]:
        """A curated MDL list by id (``/list/{id}``, paged upstream)."""
        list_id = str(_validated(validate_list_id(list_id), list_id))
        page, limit = _page_limit(page, limit)
        list_url = "%s/list/%s" % (self.base_url, quote(list_id, safe=""))
        if page > 1:
            list_url = "%s?page=%d" % (list_url, page)
        soup, final_url = await self._fetch(list_url)
        _verify_canonical(soup, final_url, list_id, "list")
        parsed = parse_drama_list(soup, list_id)
        dramas = parsed["dramas"][:limit]
        return {
            "id": parsed["id"],
            "list_id": parsed["list_id"],
            "title": parsed["title"],
            "description": parsed["description"],
            "dramas": dramas,
            "total": len(dramas),
            "page": page,
            "limit": limit,
            "has_next": _has_next_page(soup),
            "url": final_url or list_url,
            "fetched_at": _now_iso(),
        }

    _USER_LIST_STATUSES = (
        "watching",
        "completed",
        "plan_to_watch",
        "on_hold",
        "dropped",
    )

    async def get_user_drama_list(
        self,
        user_id: Any,
        page: int = 1,
        limit: int = 100,
        status: Optional[str] = None,
    ) -> Dict[str, Any]:
        """A user's drama list (``/dramalist/{user}[/{status}]``).

        ``status`` must be one of watching / completed / plan_to_watch /
        on_hold / dropped.  The upstream page may contain the whole list, so
        pagination here is slicing: ``has_next`` means more entries remain
        after the slice.
        """
        user_id = str(_validated(validate_user_id(user_id), user_id))
        page, limit = _page_limit(page, limit)
        if status is not None and status not in self._USER_LIST_STATUSES:
            raise ScraperError(
                400,
                "invalid_status",
                "status must be one of: %s." % ", ".join(self._USER_LIST_STATUSES),
            )
        user_list_url = "%s/dramalist/%s" % (
            self.base_url, quote(user_id, safe="")
        )
        if status:
            user_list_url = "%s/%s" % (user_list_url, quote(status, safe=""))
        soup, final_url = await self._fetch(user_list_url)
        _verify_canonical(soup, final_url, user_id, "dramalist")
        parsed = parse_user_drama_list(soup, user_id)
        all_dramas = parsed["dramas"]
        start = (page - 1) * limit
        dramas = all_dramas[start:start + limit]
        return {
            "username": parsed["username"],
            "user_id": parsed["user_id"],
            "status": status,
            "dramas": dramas,
            "total": len(dramas),
            "page": page,
            "limit": limit,
            "has_next": start + limit < len(all_dramas),
            "url": final_url or user_list_url,
            "fetched_at": _now_iso(),
        }

    # -- calendar / homepage ---------------------------------------------------

    async def get_airing_calendar(
        self, country: Optional[str] = None
    ) -> Dict[str, Any]:
        """Currently airing dramas grouped by weekday, with ISO dates.

        ``country`` filtering: calendar items carry no reliable country
        field, so the filter matches the ``network`` string
        case-insensitively and reports ``country_filter_applied`` honestly
        (``False`` when no country was requested).  It is a best-effort
        network-name match, not a true country filter.
        """
        calendar_url = "%s/calendar" % self.base_url
        soup, final_url = await self._fetch(calendar_url)
        parsed = parse_calendar(soup)
        days = parsed["days"]
        applied = False
        if country:
            needle = str(country).strip().lower()
            if needle:
                applied = True
                days = {
                    day: [
                        item
                        for item in items
                        if needle in (item.get("network") or "").lower()
                        or needle in (item.get("country") or "").lower()
                    ]
                    for day, items in days.items()
                }
        total = sum(len(items) for items in days.values())
        return {
            "days": days,
            "dates": parsed["dates"],
            "total": total,
            "country": country,
            "country_filter_applied": applied,
            "url": final_url or calendar_url,
            "fetched_at": _now_iso(),
        }

    async def _fetch_homepage(self) -> Tuple[BeautifulSoup, str]:
        return await self._fetch("%s/" % self.base_url)

    async def get_top_airing(self, limit: int = 20) -> Dict[str, Any]:
        """Homepage 'Top Airing Shows' rail, ranked."""
        limit = min(100, max(1, int(limit)))
        soup, final_url = await self._fetch_homepage()
        items = parse_top_airing(soup)[:limit]
        return {
            "results": items,
            "dramas": items,
            "total": len(items),
            "limit": limit,
            "url": final_url or ("%s/" % self.base_url),
            "fetched_at": _now_iso(),
        }

    async def get_birthdays(self, limit: int = 50) -> Dict[str, Any]:
        """Homepage birthday people (name, nationality, age)."""
        limit = min(200, max(1, int(limit)))
        soup, final_url = await self._fetch_homepage()
        items = parse_birthdays(soup)[:limit]
        return {
            "results": items,
            "people": items,
            "birthdays": items,
            "total": len(items),
            "limit": limit,
            "url": final_url or ("%s/" % self.base_url),
            "fetched_at": _now_iso(),
        }

    async def get_news(self, limit: int = 20) -> Dict[str, Any]:
        """Homepage news items (sponsored kept, flagged by category)."""
        limit = min(100, max(1, int(limit)))
        soup, final_url = await self._fetch_homepage()
        items = parse_news(soup)[:limit]
        return {
            "results": items,
            "news": items,
            "total": len(items),
            "limit": limit,
            "url": final_url or ("%s/" % self.base_url),
            "fetched_at": _now_iso(),
        }
