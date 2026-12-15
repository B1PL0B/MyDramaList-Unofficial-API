"""Input validation for MyDramaList identifiers and query parameters.

Every ``validate_*`` function returns the cleaned value on success and
raises :class:`~errors.ScraperError` with status ``400`` and error type
``"invalid_parameter"`` on failure. Error messages describe the expected
format but never echo the rejected input back to the client.

Identifiers are validated strictly because they are interpolated into
upstream URLs: anything outside the documented character sets (slashes,
dots forming ``..``, query strings, whitespace inside the value, ...) is
rejected rather than sanitised.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple
from urllib.parse import urlparse

from errors import ScraperError

# A drama/movie slug: numeric id, a dash, then lowercase dash-separated
# words, e.g. "58651-run-on" or "746993-my-demon".
SLUG_PATTERN = r"^\d+-[a-z0-9]+(?:-[a-z0-9]+)*$"
SLUG_RE = re.compile(SLUG_PATTERN)

# A person identifier: a bare numeric id ("14472") or a slug
# ("14472-song-kang").
PEOPLE_PATTERN = r"^(\d+|\d+-[a-z0-9]+(?:-[a-z0-9]+)*)$"
PEOPLE_RE = re.compile(PEOPLE_PATTERN)

# A user-created list id: 1-64 letters, digits, underscores, or dashes.
LIST_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
LIST_RE = re.compile(LIST_PATTERN)

# A username / user id: 1-64 letters, digits, underscores, dots, or dashes.
USER_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
USER_RE = re.compile(USER_PATTERN)

_LEADING_DIGITS_RE = re.compile(r"^(\d+)")
# First path segment of a canonical MDL URL, e.g. "58651-run-on" or "12345".
_CANONICAL_SEGMENT_RE = re.compile(r"^(\d+)(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?$")

# Generous sanity bounds: far above any real value, low enough to reject
# nonsense before it becomes an upstream request.
_MAX_EPISODE_NUMBER = 100000
_MIN_SEASONAL_YEAR = 1900
_MAX_SEASONAL_YEAR = 2100


def _invalid(message: str) -> ScraperError:
    return ScraperError(400, "invalid_parameter", message)


def _clean(value: object) -> Optional[str]:
    """Return ``value`` stripped if it is a string, else ``None``."""
    if not isinstance(value, str):
        return None
    return value.strip()


def validate_slug(s: str) -> str:
    """Validate a drama slug such as ``"58651-run-on"``; return it cleaned."""
    cleaned = _clean(s)
    if cleaned is None or not SLUG_RE.match(cleaned):
        raise _invalid(
            "Invalid slug. Expected a numeric id followed by a dash and "
            "lowercase words, e.g. '58651-run-on'."
        )
    return cleaned


def validate_people_id(s: str) -> str:
    """Validate a person id (``"14472"``) or slug (``"14472-song-kang"``)."""
    cleaned = _clean(s)
    if cleaned is None or not PEOPLE_RE.match(cleaned):
        raise _invalid(
            "Invalid people id. Expected a numeric id or a slug, "
            "e.g. '14472' or '14472-song-kang'."
        )
    return cleaned


def validate_list_id(s: str) -> str:
    """Validate a user-created list id; return it cleaned."""
    cleaned = _clean(s)
    if cleaned is None or not LIST_RE.match(cleaned):
        raise _invalid(
            "Invalid list id. Expected 1-64 letters, digits, underscores, "
            "or dashes."
        )
    return cleaned


def validate_user_id(s: str) -> str:
    """Validate a username / user id; return it cleaned."""
    cleaned = _clean(s)
    if (
        cleaned is None
        or not USER_RE.match(cleaned)
        # "." and ".." match the pattern but are path segments, not users.
        or cleaned in (".", "..")
    ):
        raise _invalid(
            "Invalid user id. Expected 1-64 letters, digits, underscores, "
            "dots, or dashes."
        )
    return cleaned


def _clean_int(value: object) -> Optional[int]:
    """Return ``value`` if it is a genuine int (bools excluded), else None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def validate_episode_number(n: int) -> int:
    """Validate an episode number (a positive integer); return it."""
    cleaned = _clean_int(n)
    if cleaned is None or not 1 <= cleaned <= _MAX_EPISODE_NUMBER:
        raise _invalid(
            f"Invalid episode number. Expected an integer between 1 and "
            f"{_MAX_EPISODE_NUMBER}."
        )
    return cleaned


def validate_seasonal(year: int, quarter: int) -> Tuple[int, int]:
    """Validate a seasonal year/quarter pair; return ``(year, quarter)``.

    Quarters follow the MDL convention: 1=winter, 2=spring, 3=summer,
    4=fall.
    """
    cleaned_year = _clean_int(year)
    if (
        cleaned_year is None
        or not _MIN_SEASONAL_YEAR <= cleaned_year <= _MAX_SEASONAL_YEAR
    ):
        raise _invalid(
            f"Invalid year. Expected an integer between "
            f"{_MIN_SEASONAL_YEAR} and {_MAX_SEASONAL_YEAR}."
        )
    cleaned_quarter = _clean_int(quarter)
    if cleaned_quarter is None or cleaned_quarter not in (1, 2, 3, 4):
        raise _invalid(
            "Invalid quarter. Expected 1 (winter), 2 (spring), "
            "3 (summer), or 4 (fall)."
        )
    return cleaned_year, cleaned_quarter


def validate_page_limit(
    page: int, limit: int, max_limit: int = 100
) -> Tuple[int, int]:
    """Validate pagination parameters; return ``(page, limit)``.

    ``page`` must be at least 1 and ``limit`` between 1 and ``max_limit``
    inclusive. Values are rejected, not clamped, so clients notice bugs in
    their own requests instead of silently receiving a different page size.
    """
    cleaned_max = _clean_int(max_limit)
    if cleaned_max is None or cleaned_max < 1:
        raise _invalid("Invalid max_limit. Expected a positive integer.")
    cleaned_page = _clean_int(page)
    if cleaned_page is None or cleaned_page < 1:
        raise _invalid("Invalid page. Expected an integer of 1 or greater.")
    cleaned_limit = _clean_int(limit)
    if cleaned_limit is None or not 1 <= cleaned_limit <= cleaned_max:
        raise _invalid(
            f"Invalid limit. Expected an integer between 1 and {cleaned_max}."
        )
    return cleaned_page, cleaned_limit


def slug_id(slug: str) -> str:
    """Return the leading numeric id of a slug, or ``""`` if there is none.

    >>> slug_id("58651-run-on")
    '58651'
    """
    if not isinstance(slug, str):
        return ""
    match = _LEADING_DIGITS_RE.match(slug.strip())
    return match.group(1) if match else ""


def canonical_id_from_url(url: str) -> str:
    """Extract the canonical numeric id from a MyDramaList URL.

    Handles drama, people, and list URLs, absolute or relative, with or
    without trailing path segments or a query string::

        https://mydramalist.com/58651-run-on          -> "58651"
        https://mydramalist.com/58651-run-on/episodes -> "58651"
        https://mydramalist.com/people/14472-song-kang -> "14472"
        /list/12345                                    -> "12345"

    Returns ``""`` when the URL carries no numeric id (for example a
    ``/dramalist/<username>`` watchlist URL).
    """
    if not isinstance(url, str) or not url.strip():
        return ""
    path = urlparse(url.strip()).path
    for segment in path.split("/"):
        if not segment:
            continue
        match = _CANONICAL_SEGMENT_RE.match(segment)
        if match:
            return match.group(1)
        # A non-numeric first segment may be a section prefix such as
        # "people" or "list"; keep scanning the remaining segments. Any
        # later segment that is a bare number or a slug is the id, while
        # words like "episodes" or "cast" never match the pattern.
    return ""
