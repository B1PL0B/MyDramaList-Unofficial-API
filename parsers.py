"""MyDramaList HTML parsers (fixture-testable; no network).

Split out of scraper.py so each module stays reviewable (and uploadable).
Selectors marked "unverified" in docstrings were written defensively and
degrade to None/empty rather than raising. A page lacking the expected
container and any no-results marker raises ScraperError(502,
"upstream_changed"); a genuinely empty page returns empty.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from errors import ScraperError
from validation import slug_id, validate_page_limit

logger = logging.getLogger(__name__)

BASE_URL = "https://mydramalist.com"

_NO_RESULTS_MARKERS = (
    "no results", "no dramas found", "no people found", "no titles found",
    "nothing found", "no reviews", "no recommendations", "no episodes",
    "no photos", "no lists found", "no entries", "not found any",
)

# ---------------------------------------------------------------------------
# Environment / small typed helpers
# ---------------------------------------------------------------------------

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _now_iso() -> str:
    """Current UTC time as an ISO-8601 string (``...Z`` suffix)."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _to_float(value: Any) -> Optional[float]:
    """Best-effort float; ``None`` on failure / empty / placeholder."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text or text.upper() in ("N/A", "-", "—"):
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _to_int(value: Any) -> Optional[int]:
    """Best-effort int (first integer in the text); ``None`` on failure."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip().replace(",", "")
    if not text or text.upper() in ("N/A", "-", "—"):
        return None
    match = re.search(r"-?\d+", text)
    if not match:
        return None
    try:
        return int(match.group(0))
    except ValueError:
        return None


def _to_year(value: Any) -> Optional[int]:
    """First plausible 4-digit year in the text; ``None`` on failure."""
    if value is None:
        return None
    match = re.search(r"\b(19\d{2}|20\d{2}|21\d{2})\b", str(value))
    if not match:
        return None
    return int(match.group(1))


def _clean(value: Any) -> str:
    """Legacy string field normalisation: ``None``/placeholder -> ``""``."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.upper() == "N/A" else text


def _abs_url(href: Optional[str]) -> str:
    href = (href or "").strip()
    if not href:
        return ""
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("//"):
        return "https:" + href
    if not href.startswith("/"):
        href = "/" + href
    return BASE_URL + href


def _img_src(img: Any) -> str:
    if img is None:
        return ""
    return (img.get("data-src") or img.get("src") or "").strip()


def _full_size_image(url: str) -> str:
    """Normalise an MDL image URL to its full-size variant.

    MDL serves every image at several sizes encoded as a one-letter suffix on
    the filename: ``_3t`` thumb, ``_3s`` small, ``_3m`` medium, ``_3c``
    cropped, ``_3f`` full.  Only the full variant is worth downloading once a
    user has picked a photo, so normalise any variant to ``f`` here.  A
    missing/odd filename is returned untouched — better a working medium
    image than a broken URL.
    """
    if not url:
        return ""
    url = url.split("?", 1)[0]  # drop cache-busting query (`?v=1`)
    return re.sub(r"_(\d+)[a-z]?(\.[A-Za-z0-9]+)$", r"_\1f\2", url)


def _slug_from_href(href: Optional[str]) -> str:
    """``/12345-some-title`` (optionally absolute / with query) -> slug."""
    path = urlparse(href or "").path.strip("/")
    first = path.split("/", 1)[0] if path else ""
    return first if re.match(r"^\d+-", first) else ""


def _people_slug_from_href(href: Optional[str]) -> str:
    """``/people/12345-some-name`` -> ``12345-some-name`` (else ``""``)."""
    path = urlparse(href or "").path.strip("/")
    parts = path.split("/") if path else []
    if len(parts) >= 2 and parts[0] == "people" and re.match(r"^\d+", parts[1]):
        return parts[1]
    return ""


def _id_from_slug(slug: str) -> Optional[str]:
    """Leading numeric id of a slug, via validation.slug_id when possible."""
    if not slug:
        return None
    try:
        value = slug_id(slug)
    except Exception:  # validation must never break parsing of a good slug
        value = None
    if value not in (None, ""):
        return str(value)
    match = re.match(r"^(\d+)", slug)
    return match.group(1) if match else None


def _has_next_page(soup: BeautifulSoup) -> bool:
    """True when MDL pagination offers an enabled 'next' link."""
    link = soup.select_one(
        "li.page-item.next:not(.disabled) a.page-link, "
        "a.page-link[rel='next'], link[rel='next']"
    )
    return link is not None


def _has_no_results_marker(soup: BeautifulSoup) -> bool:
    text = soup.get_text(" ", strip=True).lower()
    return any(marker in text for marker in _NO_RESULTS_MARKERS)


def _upstream_changed(what: str) -> ScraperError:
    return ScraperError(
        502,
        "upstream_changed",
        "MyDramaList page structure was not recognised for %s; "
        "the upstream markup may have changed." % what,
    )


def _require_container(soup: BeautifulSoup, found: bool, what: str) -> None:
    """Raise 502 when a page has neither its container nor an empty marker."""
    if not found and not _has_no_results_marker(soup):
        raise _upstream_changed(what)


def _validated(result: Any, fallback: Any) -> Any:
    """Use a validator's normalised return value when it provides one."""
    return fallback if result in (None, "") else result


def _page_limit(page: Any, limit: Any) -> Tuple[int, int]:
    """Validate (page, limit) via validation.py, tolerating its return shape."""
    result = validate_page_limit(page, limit)
    if isinstance(result, (tuple, list)) and len(result) == 2:
        page, limit = result
    return int(page), int(limit)


# ---------------------------------------------------------------------------
# Module-level parsers (fixture-testable; no network)
# ---------------------------------------------------------------------------

def _box_title_link(item: Any) -> Any:
    """Title anchor inside a result box (h6.title a, with fallbacks)."""
    title_elem = item.find("h6", class_="title") or item.find("h6")
    if title_elem is not None and title_elem.find("a") is not None:
        return title_elem.find("a")
    for anchor in item.select("a[href]"):
        if _slug_from_href(anchor.get("href")) and anchor.get_text(strip=True):
            return anchor
    return None


def parse_search_results(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse a title-search page into result dicts (all boxes, unsliced).

    Results without a year are kept (``year=""``, ``year_value=None``); only
    boxes without a valid ``/{id}-slug`` title link are dropped.
    """
    boxes = soup.find_all("div", class_="box")
    _require_container(
        soup,
        bool(boxes) or soup.select_one("a[href]") is not None and _has_no_results_marker(soup),
        "search results",
    )
    results: List[Dict[str, Any]] = []
    for item in boxes:
        try:
            link_elem = _box_title_link(item)
            if link_elem is None:
                continue
            link = link_elem.get("href") or ""
            slug = _slug_from_href(link)
            if not slug or "/article/" in link:
                continue
            title = link_elem.get_text(strip=True)
            if not title:
                continue

            year = ""
            year_elem = item.find("span", class_="text-muted")
            if year_elem is not None:
                year_match = re.search(r"(\d{4})", year_elem.get_text(strip=True))
                year = year_match.group(1) if year_match else ""
            if not year:
                year_match = re.search(r"\((\d{4})\)", item.get_text(" ", strip=True))
                year = year_match.group(1) if year_match else ""

            img_elem = item.find("img", class_="lazy") or item.find("img")
            rating_elem = item.find("span", class_="score") or item.select_one(".score")
            rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""

            results.append(
                {
                    "title": title,
                    "slug": slug,
                    "id": _id_from_slug(slug),
                    "year": year,
                    "year_value": _to_year(year),
                    "image": _img_src(img_elem),
                    "rating": rating,
                    "rating_value": _to_float(rating),
                    "url": _abs_url(link),
                }
            )
        except Exception as exc:  # one malformed box must not sink the page
            logger.error("Error parsing search result item: %s", exc)
            continue
    return results


def parse_people_search(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse a people-search page (``/search?adv=people``).

    Selectors reuse the title-search box layout with ``/people/{id}-slug``
    links; the bio snippet / nationality extraction is defensive (unverified
    against live people-search HTML) and degrades to ``""`` / ``None``.
    """
    boxes = soup.find_all("div", class_="box")
    _require_container(soup, bool(boxes), "people search results")
    results: List[Dict[str, Any]] = []
    for item in boxes:
        try:
            link_elem = None
            for anchor in item.select("a[href]"):
                if _people_slug_from_href(anchor.get("href")) and anchor.get_text(strip=True):
                    link_elem = anchor
                    break
            if link_elem is None:
                continue
            link = link_elem.get("href") or ""
            slug = _people_slug_from_href(link)
            name = link_elem.get_text(strip=True)
            if not slug or not name:
                continue

            img_elem = item.find("img", class_="lazy") or item.find("img")

            description = ""
            for candidate in item.select("p, div.text-muted, span.text-muted, .bio"):
                text = candidate.get_text(" ", strip=True)
                if text and text != name and len(text) > len(name):
                    description = text
                    break

            nationality: Optional[str] = None
            for candidate in item.select("span.text-muted, div.text-muted, small"):
                text = candidate.get_text(" ", strip=True)
                # A bare nationality line, e.g. "South Korean" / "Chinese, 38".
                nat_match = re.match(r"^([A-Z][A-Za-z ]+?)(?:,\s*\d{1,3})?$", text)
                if nat_match and len(text) <= 40 and text != name:
                    nationality = nat_match.group(1).strip()
                    break

            results.append(
                {
                    "name": name,
                    "slug": slug,
                    "people_id": _id_from_slug(slug),
                    "image": _img_src(img_elem),
                    "url": _abs_url(link),
                    "description": description,
                    "bio": description,
                    "nationality": nationality,
                }
            )
        except Exception as exc:
            logger.error("Error parsing people search item: %s", exc)
            continue
    return results


def _people_link_entry(anchor: Any) -> Dict[str, Any]:
    href = anchor.get("href") or ""
    slug = _people_slug_from_href(href)
    return {
        "name": anchor.get_text(strip=True),
        "slug": slug,
        "people_id": _id_from_slug(slug) if slug else None,
        "profile_url": _abs_url(href),
        "url": _abs_url(href),
    }


def parse_drama_details(soup: BeautifulSoup, slug: str) -> Dict[str, Any]:
    """Parse a drama/movie detail page.  Legacy fields preserved verbatim."""
    title_elem = soup.select_one("h1.film-title")
    _require_container(
        soup,
        title_elem is not None or soup.select_one("div.app-body") is not None,
        "drama details",
    )

    details: Dict[str, Any] = {
        "slug": slug,
        "id": _id_from_slug(slug),
        "url": "%s/%s" % (BASE_URL, slug),
        "title": title_elem.get_text(strip=True) if title_elem else "",
        "image": "",
        "synopsis": "",
        "type": "",
        "country": "",
        "episodes": "",
        "aired": "",
        "aired_on": "",
        "original_network": "",
        "duration": "",
        "content_rating": "",
        "score_details": "",
        "ranked": "",
        "popularity": "",
        "watchers": "",
        "native_title": "",
        "also_known_as": [],
        "genres": [],
        "tags": [],
        "rating": "",
        "directors": [],
        "screenwriters": [],
        "cast_overview": [],
    }

    img_elem = soup.select_one("div.film-cover img")
    details["image"] = _img_src(img_elem)

    synopsis_elem = soup.select_one("div.show-synopsis > p") or soup.select_one(
        "div.show-synopsis"
    )
    if synopsis_elem is not None:
        details["synopsis"] = (
            synopsis_elem.get_text(" ", strip=True).replace(" Edit Translation", "")
        )

    # --- Sidebar Details & Statistics boxes ---
    for box in soup.select("div.content-side .box"):
        header_elem = box.select_one(".box-header h3")
        if header_elem is None:
            continue
        header = header_elem.get_text(strip=True)
        if header == "Details":
            for item in box.select("li.list-item"):
                item_text = item.get_text(" ", strip=True)
                if "Drama:" in item_text or "Movie:" in item_text:
                    details["type"] = re.sub(r"^(Drama|Movie):", "", item_text).strip()
                elif "Country:" in item_text:
                    details["country"] = item_text.replace("Country:", "").strip()
                elif "Episodes:" in item_text:
                    details["episodes"] = item_text.replace("Episodes:", "").strip()
                elif "Aired On:" in item_text:
                    details["aired_on"] = item_text.replace("Aired On:", "").strip()
                elif "Aired:" in item_text:
                    details["aired"] = item_text.replace("Aired:", "").strip()
                elif "Original Network:" in item_text:
                    network_elem = item.find("a")
                    details["original_network"] = (
                        network_elem.get_text(strip=True)
                        if network_elem
                        else item_text.replace("Original Network:", "").strip()
                    )
                elif "Duration:" in item_text:
                    details["duration"] = item_text.replace("Duration:", "").strip()
                elif "Content Rating:" in item_text:
                    details["content_rating"] = item_text.replace(
                        "Content Rating:", ""
                    ).strip()
        elif header == "Statistics":
            for item in box.select("li.list-item"):
                item_text = item.get_text(" ", strip=True)
                if "Score:" in item_text:
                    details["score_details"] = item_text.replace("Score:", "").strip()
                elif "Ranked:" in item_text:
                    details["ranked"] = item_text.replace("Ranked:", "").strip()
                elif "Popularity:" in item_text:
                    details["popularity"] = item_text.replace("Popularity:", "").strip()
                elif "Watchers:" in item_text:
                    details["watchers"] = item_text.replace("Watchers:", "").strip()

    # --- Main list items: native title, AKA, genres, tags, crew ---
    for item in soup.select("li.list-item"):
        key_elem = item.find("b")
        if key_elem is None:
            continue
        key = key_elem.get_text(strip=True)
        if "Native Title:" in key:
            details["native_title"] = item.get_text().replace(key, "", 1).strip()
        elif "Also Known As:" in key:
            details["also_known_as"] = [
                part.strip()
                for part in item.get_text().replace(key, "", 1).split(",")
                if part.strip()
            ]
        elif "Genres:" in key:
            details["genres"] = [a.get_text(strip=True) for a in item.select("a")]
        elif "Tags:" in key:
            tags = [a.get_text(strip=True) for a in item.select("a")]
            details["tags"] = [tag for tag in tags if tag != "(Vote tags)"]
        elif key.rstrip(":").lower() in ("director", "directors"):
            details["directors"] = [
                _people_link_entry(a) for a in item.select("a[href]")
            ]
        elif key.rstrip(":").lower() in ("screenwriter", "screenwriters", "writer"):
            details["screenwriters"] = [
                _people_link_entry(a) for a in item.select("a[href]")
            ]

    rating_elem = soup.select_one(".hfs b")
    details["rating"] = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""

    # --- Cast overview (defensive; unverified selector set) ---
    # Prefer a block introduced by a "Cast" heading; fall back to known
    # container classes.  Entries need a /people/ link plus a name.
    cast_items: List[Any] = []
    for heading in soup.find_all(["h2", "h3", "h4", "h5"]):
        if "cast" in heading.get_text(strip=True).lower():
            container = heading.find_next(["ul", "div"])
            if container is not None:
                cast_items = container.select("li.list-item, li, .list-item")
            if cast_items:
                break
    if not cast_items:
        cast_items = soup.select(
            ".cast-credits li.list-item, .people-list li.list-item, "
            "div.box-body ul.list li.list-item"
        )
    seen_people = set()
    for item in cast_items:
        anchor = None
        for candidate in item.select("a[href]"):
            if _people_slug_from_href(candidate.get("href")) and candidate.get_text(strip=True):
                anchor = candidate
                break
        if anchor is None:
            continue
        entry = _people_link_entry(anchor)
        if entry["slug"] in seen_people:
            continue
        seen_people.add(entry["slug"])
        character = ""
        small = item.find("small")
        if small is not None:
            character = small.get_text(strip=True)
        else:
            muted = item.select_one(".text-muted, div.name + div")
            if muted is not None:
                character = muted.get_text(strip=True)
        entry["character"] = character
        entry["image"] = _img_src(item.find("img"))
        details["cast_overview"].append(entry)

    # --- Typed companions ---
    score_match = re.search(
        r"(\d+(?:\.\d+)?)\s*\(scored by\s*([\d,]+)", details["score_details"]
    )
    details["rating_value"] = _to_float(details["rating"])
    details["score_value"] = (
        _to_float(score_match.group(1)) if score_match else details["rating_value"]
    )
    details["score_votes"] = _to_int(score_match.group(2)) if score_match else None
    details["votes_value"] = details["score_votes"]
    details["episodes_count"] = _to_int(details["episodes"])
    details["ranked_value"] = _to_int(details["ranked"])
    details["rank"] = details["ranked_value"]
    details["popularity_value"] = _to_int(details["popularity"])
    details["watchers_value"] = _to_int(details["watchers"])
    details["watchers_count"] = details["watchers_value"]
    details["year"] = ""
    year_match = re.search(r"(\d{4})", details["aired"])
    if year_match:
        details["year"] = year_match.group(1)
    details["year_value"] = _to_year(details["year"] or details["aired"])
    return details


def parse_cast(soup: BeautifulSoup) -> Dict[str, Any]:
    """Parse ``/{slug}/cast`` grouped by role heading (legacy shape)."""
    role_headers = soup.find_all("h3", class_="header")
    _require_container(
        soup,
        bool(role_headers) or soup.select_one("div.app-body") is not None,
        "cast page",
    )
    cast_by_role: Dict[str, List[Dict[str, Any]]] = {}
    for header in role_headers:
        role_name = header.get_text(strip=True)
        cast_list: List[Dict[str, Any]] = []
        cast_container = header.find_next_sibling("ul", class_="list")
        if cast_container is None:
            continue
        for item in cast_container.find_all("li", class_="list-item"):
            try:
                name_elem = item.find("a", class_="text-primary")
                if name_elem is None:
                    continue
                bold = name_elem.find("b")
                name = bold.get_text(strip=True) if bold else name_elem.get_text(strip=True)
                profile_url = name_elem.get("href", "") or ""
                character_role = ""
                role_div = name_elem.find_next_sibling("div")
                if role_div is not None and role_div.find("small") is not None:
                    character_role = role_div.find("small").get_text(strip=True)
                people_slug = _people_slug_from_href(profile_url)
                cast_list.append(
                    {
                        "name": name,
                        "character": character_role,
                        "image": _img_src(item.find("img")),
                        "profile_url": _abs_url(profile_url),
                        "url": _abs_url(profile_url),
                        "slug": people_slug,
                        "people_id": _id_from_slug(people_slug) if people_slug else None,
                    }
                )
            except Exception as exc:
                logger.error("Error parsing individual cast member: %s", exc)
                continue
        if cast_list:
            cast_by_role[role_name] = cast_list
    total = sum(len(members) for members in cast_by_role.values())
    return {"cast": cast_by_role, "total": total}


def parse_episodes(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse ``/{slug}/episodes`` list items."""
    episode_items = soup.find_all("div", class_="episode")
    _require_container(
        soup,
        bool(episode_items) or soup.select_one("div.app-body") is not None,
        "episodes page",
    )
    episodes: List[Dict[str, Any]] = []
    for item in episode_items:
        try:
            title_elem = item.select_one("h2.title > a")
            full_title = title_elem.get_text(strip=True) if title_elem else ""
            number_match = re.search(r"Episode\s+(\d+)", full_title)
            episode_num = number_match.group(1) if number_match else ""
            air_date_elem = item.find("div", class_="air-date")
            episodes.append(
                {
                    "episode_number": episode_num,
                    "episode_number_value": _to_int(episode_num),
                    "title": full_title,
                    "air_date": air_date_elem.get_text(strip=True) if air_date_elem else "",
                }
            )
        except Exception as exc:
            logger.error("Error parsing episode: %s", exc)
            continue
    return episodes


def parse_episode_detail(
    soup: BeautifulSoup, slug: str, episode_number: int
) -> Dict[str, Any]:
    """Parse ``/{slug}/episode/{n}`` (description + cover image + meta)."""
    title_elem = soup.select_one("h1.film-title, h1")
    _require_container(
        soup,
        title_elem is not None or soup.select_one("div.app-body") is not None,
        "episode page",
    )
    episode_url = "%s/%s/episode/%d" % (BASE_URL, slug, episode_number)
    data: Dict[str, Any] = {
        "episode_number": str(episode_number),
        "episode_number_value": int(episode_number),
        "url": episode_url,
        "title": title_elem.get_text(strip=True) if title_elem else "Episode %d" % episode_number,
        "image": "",
        "description": "",
        "air_date": "",
        "rating": "",
        "season": "",
    }

    img_elem = (
        soup.select_one(".episode-cover img")
        or soup.select_one(".box-body img.img-responsive")
        or soup.select_one("img.img-responsive")
        or soup.select_one(".film-cover img")
    )
    data["image"] = _img_src(img_elem)

    desc_elem = (
        soup.select_one("div.show-episode-description")
        or soup.select_one(".episode-description")
        or soup.select_one("div.episode-synopsis")
        or soup.select_one("div.show-synopsis")
    )
    if desc_elem is not None:
        for anchor in desc_elem.find_all("a"):
            anchor.decompose()
        data["description"] = desc_elem.get_text(" ", strip=True)
    else:
        og_desc = soup.select_one("meta[property='og:description']")
        data["description"] = (
            og_desc.get("content") if og_desc is not None and og_desc.get("content") else ""
        )

    aired_elem = soup.select_one("div.air-date, span.air-date, .episode-aired")
    if aired_elem is not None:
        data["air_date"] = aired_elem.get_text(strip=True)
    else:
        for element in soup.find_all(["p", "div", "span", "li"]):
            text = element.get_text(strip=True)
            if text.startswith("Aired:") and len(text) < 60:
                data["air_date"] = text.replace("Aired:", "").strip()
                break

    rating_elem = soup.select_one(".hfs b, .score")
    data["rating"] = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
    data["rating_value"] = _to_float(data["rating"])

    for element in soup.find_all(["p", "div", "span", "li"]):
        text = element.get_text(strip=True)
        if text.startswith("Season:") and len(text) < 20:
            data["season"] = text.replace("Season:", "").strip()
            break
    data["season_value"] = _to_int(data["season"])
    return data


_REVIEW_SUBSCORES = ("story", "acting", "music", "rewatch")


def _review_sub_scores(item: Any) -> Dict[str, Optional[float]]:
    """Defensive sub-score extraction (unverified selectors).

    Tries labelled elements first (``.rating-story .score`` style), then a
    ``Story: 9.0`` / ``Rewatch Value 8.5`` text pattern inside the review.
    Anything unparseable stays ``None``.
    """
    scores: Dict[str, Optional[float]] = {name: None for name in _REVIEW_SUBSCORES}
    labels = {
        "story": ("story",),
        "acting": ("acting", "cast"),
        "music": ("music",),
        "rewatch": ("rewatch value", "rewatch"),
    }
    for name, variants in labels.items():
        for variant in variants:
            css_name = variant.replace(" ", "-")
            element = item.select_one(
                ".rating-%s .score, .%s-score, [data-rating='%s']" % (css_name, css_name, css_name)
            )
            if element is not None:
                scores[name] = _to_float(element.get_text(strip=True))
                if scores[name] is not None:
                    break
    text = item.get_text(" ", strip=True)
    for name, variants in labels.items():
        if scores[name] is not None:
            continue
        for variant in variants:
            match = re.search(
                r"\b%s\b\s*(?:value)?\s*[:\-]?\s*(\d+(?:\.\d+)?)" % re.escape(variant),
                text,
                flags=re.IGNORECASE,
            )
            if match:
                scores[name] = _to_float(match.group(1))
                break
    return scores


def parse_reviews(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse ``/{slug}/reviews`` items (unsliced)."""
    review_items = soup.find_all("div", class_="review")
    _require_container(
        soup,
        bool(review_items) or soup.select_one("div.app-body") is not None,
        "reviews page",
    )
    reviews: List[Dict[str, Any]] = []
    for item in review_items:
        try:
            author_elem = item.find("a", class_="text-primary")
            rating_elem = item.select_one(".rating-overall .score") or item.select_one(".score")
            rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
            content_elem = item.find("div", class_="review-body")
            paragraphs = content_elem.find_all("p") if content_elem is not None else []
            content = "\n".join(p.get_text(" ", strip=True) for p in paragraphs)
            if not content and content_elem is not None:
                content = content_elem.get_text(" ", strip=True)
            date_elem = item.find("small", class_="datetime")
            sub_scores = _review_sub_scores(item)
            review: Dict[str, Any] = {
                "author": author_elem.get_text(strip=True) if author_elem else "",
                "rating": rating,
                "rating_value": _to_float(rating),
                "content": content,
                "date": date_elem.get_text(strip=True) if date_elem else "",
                "sub_scores": sub_scores,
            }
            for name in _REVIEW_SUBSCORES:
                review["%s_score" % name] = sub_scores[name]
            reviews.append(review)
        except Exception as exc:
            logger.error("Error parsing review: %s", exc)
            continue
    return reviews


def parse_recommendations_page(
    soup: BeautifulSoup,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Parse one ``/{slug}/recs`` page -> (items, has_next)."""
    rec_items = soup.select("div.box-body.b-t")
    _require_container(
        soup,
        bool(rec_items) or soup.select_one("div.app-body") is not None,
        "recommendations page",
    )
    recommendations: List[Dict[str, Any]] = []
    for item in rec_items:
        try:
            title_elem = item.select_one("b a")
            if title_elem is None:
                continue
            title_full = title_elem.get_text(strip=True)
            title_match = re.match(r"(.+?)\s*\((\d{4})\)", title_full)
            title = title_match.group(1).strip() if title_match else title_full
            year = title_match.group(2) if title_match else ""
            link = title_elem.get("href") or ""
            rec_slug = _slug_from_href(link) or link.rstrip("/").split("/")[-1]

            rating_elem = item.select_one(".score")
            rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
            author_elem = item.select_one("span.recs-author a")
            recommended_by = author_elem.get_text(strip=True) if author_elem else ""
            votes_elem = item.select_one(".like-cnt")
            votes = votes_elem.get_text(strip=True) if votes_elem else "0"

            reason_lines: List[str] = []
            reason_container = item.select_one("div.recs-body")
            if reason_container is not None:
                # Work on a copy-free basis: strip metadata nodes first.
                for meta in reason_container.select(
                    ".recs-author, .like-cnt, .btn-menu, .more-recs"
                ):
                    meta.decompose()
                raw_text = reason_container.get_text("\n", strip=True)
                raw_text = raw_text.replace("Recommended by", "").strip()
                lines = [part.strip() for part in raw_text.split("\n") if part.strip()]
                cleaned: List[str] = []
                for line in lines:
                    if line == "Recommended by" or (recommended_by and line == recommended_by):
                        break
                    if line == votes and len(line) < 10:
                        continue
                    cleaned.append(line)
                if any(line.startswith("-") for line in cleaned):
                    reason_lines = [
                        line.lstrip("-").strip() for line in cleaned if line.startswith("-")
                    ] or cleaned
                else:
                    reason_lines = cleaned

            recommendations.append(
                {
                    "title": title,
                    "year": year,
                    "year_value": _to_year(year),
                    "slug": rec_slug,
                    "url": _abs_url(link),
                    "image": _img_src(item.select_one("img")),
                    "rating": rating,
                    "rating_value": _to_float(rating),
                    "reasons": reason_lines,
                    "recommended_by": recommended_by,
                    "votes": votes,
                    "votes_value": _to_int(votes),
                }
            )
        except Exception as exc:
            logger.error("Error parsing recommendation: %s", exc)
            continue
    return recommendations, _has_next_page(soup)


def parse_person(soup: BeautifulSoup, people_id: Any) -> Dict[str, Any]:
    """Parse ``/people/{id}`` (profile, personal info, filmography)."""
    name_elem = soup.select_one("h1.film-title")
    _require_container(soup, name_elem is not None, "person page")
    people_id_str = str(people_id)
    data: Dict[str, Any] = {
        "id": people_id_str,
        "people_id": people_id_str,
        "url": "%s/people/%s" % (BASE_URL, people_id_str),
        "name": name_elem.get_text(strip=True) if name_elem else "",
        "image": "",
        "image_full": "",
        "personal_info": {},
        "biography": "",
        "filmography": {},
    }

    img_elem = soup.select_one(".profile-image img, .box-body img.img-responsive")
    data["image"] = _img_src(img_elem)
    # The profile <img> is a cropped thumbnail (`_5c`); expose the full-size
    # variant alongside it.  Additive: `image` keeps its old value.
    data["image_full"] = _full_size_image(data["image"])

    info: Dict[str, str] = {}
    details_box = soup.select_one("div.box.clear.hidden-sm-down")
    if details_box is not None:
        for item in details_box.select("ul.list > li.list-item"):
            key_elem = item.find("b")
            if key_elem is None:
                continue
            key = (
                key_elem.get_text(strip=True)
                .replace(":", "")
                .strip()
                .lower()
                .replace(" ", "_")
            )
            value = item.get_text().replace(key_elem.get_text(), "", 1).strip()
            info[key] = value
    data["personal_info"] = info
    data["age"] = _to_int(info.get("age"))
    data["nationality"] = info.get("nationality") or None

    bio_container = soup.select_one("div.col-sm-8.col-lg-12.col-md-12")
    if bio_container is not None:
        bio_texts = [
            text.strip()
            for text in bio_container.find_all(string=True, recursive=False)
            if text.strip()
        ]
        data["biography"] = " ".join(bio_texts)

    filmography: Dict[str, List[Dict[str, Any]]] = {}
    for header in soup.select("div.box-body > h5.header"):
        category = header.get_text(strip=True)
        table = header.find_next_sibling("table", class_="film-list")
        if table is None:
            continue
        entries: List[Dict[str, Any]] = []
        for row in table.select("tbody > tr"):
            year_cell = row.select_one("td.year")
            year = _clean(year_cell.get_text(strip=True)) if year_cell else ""

            # The FIRST anchor inside `td.title` wraps the thumbnail <img>;
            # the real title anchor is the bolded one.  Fall back through the
            # other places MDL keeps the name so a row with no link (TBA
            # titles) still reports a title.
            title_cell = row.select_one("td.title")
            title_link = title_cell.select_one("b a[href]") if title_cell else None
            if title_link is None and title_cell is not None:
                for anchor in title_cell.select("a[href]"):
                    if anchor.get_text(strip=True):
                        title_link = anchor
                        break

            title = ""
            href = ""
            if title_link is not None:
                title = title_link.get_text(strip=True) or (
                    title_link.get("title") or ""
                ).strip()
                href = title_link.get("href") or ""
            elif title_cell is not None:
                bold = title_cell.find("b")
                if bold is not None:
                    title = bold.get_text(strip=True)
                if not title:
                    thumb = title_cell.find("img")
                    if thumb is not None:
                        title = (thumb.get("alt") or thumb.get("title") or "").strip()

            entry_slug = _slug_from_href(href)
            role_div = row.select_one("td.role > div.name")
            role_text_div = row.select_one("td.role > div.text-muted")
            rating_div = row.select_one("td.text-center > div.text-sm")
            rating = _clean(rating_div.get_text(strip=True)) if rating_div else ""
            entries.append(
                {
                    "year": year,
                    "year_value": _to_year(year),
                    "title": title,
                    "slug": entry_slug,
                    "url": ("%s/%s" % (BASE_URL, entry_slug)) if entry_slug else "",
                    "character_name": role_div.get_text(strip=True) if role_div else "",
                    "role": role_text_div.get_text(strip=True) if role_text_div else "",
                    "rating": rating,
                    "rating_value": _to_float(rating),
                }
            )
        # MDL renders MORE THAN ONE box under the same heading for some
        # people; merge instead of clobbering, de-duplicating by slug.
        bucket = filmography.setdefault(category, [])
        seen = {entry["slug"] for entry in bucket if entry.get("slug")}
        for entry in entries:
            entry_slug = entry.get("slug")
            if entry_slug and entry_slug in seen:
                continue
            if entry_slug:
                seen.add(entry_slug)
            bucket.append(entry)
    data["filmography"] = filmography
    return data


def parse_person_photos(
    soup: BeautifulSoup, people_id: Any, limit: int = 12
) -> Dict[str, Any]:
    """Parse ``/people/{id}/photos`` (full-size URLs, newest first).

    The gallery lays each photo out as
    ``<a class="block" href="/photos/{hash}_{n}"><img ...></a>``; anchoring
    on that href keeps the sidebar profile picture out of the results.  An
    empty gallery is a valid answer, not an error.
    """
    name_elem = soup.select_one("h1.film-title")
    _require_container(
        soup,
        name_elem is not None or soup.select_one("div.app-body") is not None,
        "person photos page",
    )
    people_id_str = str(people_id)
    photos: List[Dict[str, str]] = []
    seen = set()
    for anchor in soup.select('a.block[href^="/photos/"]'):
        img = anchor.find("img")
        if img is None:
            continue
        thumb = _img_src(img)
        if not thumb:
            continue
        full = _full_size_image(thumb)
        if full in seen:
            continue
        seen.add(full)
        photos.append(
            {
                "image": full,
                "thumbnail": thumb,
                "page": _abs_url(anchor.get("href") or ""),
            }
        )
        if len(photos) >= max(1, int(limit)):
            break
    return {
        "id": people_id_str,
        "people_id": people_id_str,
        "url": "%s/people/%s/photos" % (BASE_URL, people_id_str),
        "name": name_elem.get_text(strip=True) if name_elem else "",
        "photos": photos,
        "total": len(photos),
    }


def parse_seasonal(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse ``/shows/top?year=&season=`` result boxes (unsliced)."""
    boxes = soup.find_all("div", class_="box")
    _require_container(soup, bool(boxes), "seasonal page")
    dramas: List[Dict[str, Any]] = []
    for item in boxes:
        try:
            link_elem = _box_title_link(item)
            if link_elem is None:
                continue
            link = link_elem.get("href") or ""
            slug = _slug_from_href(link)
            if not slug:
                continue
            title = link_elem.get_text(strip=True)
            year_match = re.search(r"\((\d{4})\)", item.get_text(" ", strip=True))
            year = year_match.group(1) if year_match else ""
            rating_elem = item.find("span", class_="score") or item.select_one(".score")
            rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
            dramas.append(
                {
                    "title": title,
                    "slug": slug,
                    "id": _id_from_slug(slug),
                    "year": year,
                    "year_value": _to_year(year),
                    "image": _img_src(item.find("img", class_="lazy") or item.find("img")),
                    "rating": rating,
                    "rating_value": _to_float(rating),
                    "url": _abs_url(link),
                }
            )
        except Exception as exc:
            logger.error("Error parsing seasonal drama: %s", exc)
            continue
    return dramas


def parse_drama_list(soup: BeautifulSoup, list_id: Any) -> Dict[str, Any]:
    """Parse ``/list/{id}`` (unsliced; caller applies page/limit)."""
    title_elem = soup.find("h1")
    list_element = soup.select_one("ul.list-group")
    _require_container(
        soup, title_elem is not None or list_element is not None, "drama list page"
    )
    description_elem = soup.select_one("div.box-header .description")
    dramas: List[Dict[str, Any]] = []
    for item in soup.select("ul.list-group li.list-group-item"):
        try:
            drama_title_elem = item.select_one("h2.title > a")
            if drama_title_elem is None:
                continue
            link = drama_title_elem.get("href") or ""
            slug = _slug_from_href(link) or link.rstrip("/").split("/")[-1]
            rating_elem = item.select_one(".score")
            rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
            year_match = re.search(r"\((\d{4})\)", item.get_text(" ", strip=True))
            year = year_match.group(1) if year_match else ""
            dramas.append(
                {
                    "title": drama_title_elem.get_text(strip=True),
                    "slug": slug,
                    "id": _id_from_slug(slug),
                    "year": year,
                    "year_value": _to_year(year),
                    "image": _img_src(item.find("img", class_="lazy") or item.find("img")),
                    "rating": rating,
                    "rating_value": _to_float(rating),
                    "url": _abs_url(link),
                }
            )
        except Exception as exc:
            logger.error("Error parsing list item: %s", exc)
            continue
    return {
        "id": str(list_id),
        "list_id": str(list_id),
        "title": title_elem.get_text(strip=True) if title_elem else "",
        "description": description_elem.get_text(strip=True) if description_elem else "",
        "dramas": dramas,
        "total": len(dramas),
        "url": "%s/list/%s" % (BASE_URL, list_id),
    }


def parse_user_drama_list(soup: BeautifulSoup, user_id: Any) -> Dict[str, Any]:
    """Parse ``/dramalist/{user}`` sections (unsliced)."""
    header = soup.select_one("h1.mdl-style-header")
    sections = soup.find_all("div", class_="mdl-style-list")
    _require_container(
        soup, header is not None or bool(sections), "user drama list page"
    )
    username_elem = soup.select_one("h1.mdl-style-header a")
    username = username_elem.get_text(strip=True) if username_elem else str(user_id)
    dramas: List[Dict[str, Any]] = []
    for section in sections:
        status_header = section.find("h3", class_="mdl-style-list-label")
        status = status_header.get_text(strip=True) if status_header else "Unknown"
        for row in section.select("table > tbody > tr"):
            try:
                title_elem = row.find("a", class_="title")
                if title_elem is None:
                    continue
                link = title_elem.get("href") or ""
                slug = _slug_from_href(link) or link.rstrip("/").split("/")[-1]
                rating_elem = row.select_one("td.mdl-style-col-score .score")
                rating = ""
                if rating_elem is not None:
                    raw_rating = rating_elem.get_text(strip=True)
                    rating = raw_rating if raw_rating not in ("0.0", "N/A") else ""
                dramas.append(
                    {
                        "title": title_elem.get_text(strip=True),
                        "slug": slug,
                        "id": _id_from_slug(slug),
                        "status": status,
                        "rating": rating,
                        "rating_value": _to_float(rating),
                        "image": _img_src(row.find("img")),
                        "url": _abs_url(link),
                    }
                )
            except Exception as exc:
                logger.error("Error parsing user list item: %s", exc)
                continue
    return {
        "username": username,
        "user_id": str(user_id),
        "dramas": dramas,
        "total": len(dramas),
        "url": "%s/dramalist/%s" % (BASE_URL, user_id),
    }


_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _current_week_dates() -> Dict[str, str]:
    """ISO dates (Mon..Sun, UTC) for the week containing today."""
    today = datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    return {
        day: (monday + timedelta(days=index)).isoformat()
        for index, day in enumerate(_WEEKDAYS)
    }


def parse_calendar(soup: BeautifulSoup) -> Dict[str, Any]:
    """Parse ``/calendar`` grouped by weekday.

    Each item keeps the legacy ``network`` string; ``timezone`` mirrors it
    only when it actually looks like a timezone (contains ``/``, e.g.
    ``Asia/Seoul``), else ``None`` — the old parser stuffed a popover title
    into ``network``, which is not always a network at all.
    """
    day_headers = [
        header
        for header in soup.find_all("h2")
        if any(day in header.get_text(strip=True) for day in _WEEKDAYS)
    ]
    _require_container(soup, bool(day_headers), "calendar page")
    calendar_data: Dict[str, List[Dict[str, Any]]] = {day: [] for day in _WEEKDAYS}
    total = 0
    for day in _WEEKDAYS:
        day_header = None
        for header in soup.find_all("h2"):
            if day in header.get_text(strip=True):
                day_header = header
                break
        if day_header is None:
            continue
        container = day_header.find_next_sibling("div", class_="row")
        if container is None:
            continue
        for item in container.select(".col-md-6, .col-lg-6"):
            try:
                title_elem = item.select_one("a.text-primary._600")
                title = title_elem.get_text(strip=True) if title_elem else ""
                if not title:
                    continue
                cover_link = item.select_one(".cover-sm a")
                link = cover_link.get("href") if cover_link is not None else ""
                slug = _slug_from_href(link or "")
                ep_elem = item.select_one(".text-sm")
                episode = ep_elem.get_text(strip=True) if ep_elem else ""
                episode_match = re.search(r"(\d+)", episode)
                time_elem = item.select_one(".release-time")
                network_elem = item.select_one(".calendar-popover-title")
                network = network_elem.get_text(strip=True) if network_elem else ""
                rating_elem = item.select_one(".score")
                rating = _clean(rating_elem.get_text(strip=True)) if rating_elem else ""
                calendar_data[day].append(
                    {
                        "title": title,
                        "slug": slug,
                        "id": _id_from_slug(slug) if slug else None,
                        "url": _abs_url(link or ""),
                        "image": _img_src(item.select_one("img.img-responsive") or item.find("img")),
                        "rating": rating,
                        "rating_value": _to_float(rating),
                        "episode": episode,
                        "episode_number": episode_match.group(1) if episode_match else "",
                        "episode_number_value": _to_int(episode),
                        "air_time": time_elem.get_text(" ", strip=True) if time_elem else "",
                        "network": network,
                        "timezone": network if "/" in network else None,
                    }
                )
                total += 1
            except Exception as exc:
                logger.error("Error parsing calendar drama item: %s", exc)
                continue
    return {"days": calendar_data, "dates": _current_week_dates(), "total": total}


def _homepage_recognisable(soup: BeautifulSoup) -> bool:
    """Any known homepage section present?  (Top Airing / news / birthdays.)"""
    text = soup.get_text(" ", strip=True).lower()
    if "top airing" in text:
        return True
    if soup.select_one("a[href*='news.mydramalist.com/article/']") is not None:
        return True
    for anchor in soup.select("a[href]"):
        if _people_slug_from_href(anchor.get("href")) and re.search(
            r",\s*\d{1,3}\b", anchor.get_text(" ", strip=True)
        ):
            return True
    return False


def parse_top_airing(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse the homepage 'Top Airing Shows' rail.

    Rendered homepage (checked 2026-12-15) shows entries as
    ``1 [poster] Title 8.1 · 10,928 Watchers`` linking to ``/{id}-slug``.
    The exact wrapper classes are unverified, so this anchors on the
    heading text and climbs to the smallest ancestor holding title links,
    then parses rank / rating / watchers out of each anchor's text with
    regexes.  Section absent but homepage recognisable -> empty list;
    homepage unrecognisable -> 502 upstream_changed.
    """
    heading = None
    for candidate in soup.find_all(["h1", "h2", "h3", "h4", "h5"]):
        if "top airing" in candidate.get_text(strip=True).lower():
            heading = candidate
            break
    if heading is None:
        if _homepage_recognisable(soup):
            return []
        raise _upstream_changed("homepage top airing section")

    container = heading
    anchors: List[Any] = []
    for _ in range(6):
        parent = container.parent
        if parent is None:
            break
        container = parent
        anchors = [
            anchor
            for anchor in container.select("a[href]")
            if _slug_from_href(anchor.get("href"))
        ]
        if anchors:
            break
    if not anchors:
        # Heading present, no entries: genuinely empty section.
        return []

    items: List[Dict[str, Any]] = []
    seen = set()
    for anchor in anchors:
        slug = _slug_from_href(anchor.get("href"))
        if not slug or slug in seen:
            continue
        seen.add(slug)
        text = anchor.get_text(" ", strip=True)
        watchers_match = re.search(r"([\d,]+)\s*Watchers", text, flags=re.IGNORECASE)
        watchers = watchers_match.group(1) if watchers_match else ""
        rating_match = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:·|•|-)?\s*[\d,]+\s*Watchers", text, flags=re.IGNORECASE)
        if rating_match is None:
            rating_match = re.search(r"\b(\d\.\d)\b", text)
        rating = rating_match.group(1) if rating_match else ""
        rank_match = re.match(r"^\s*(\d{1,3})\b", text)
        rank = int(rank_match.group(1)) if rank_match else len(items) + 1

        img = anchor.find("img")
        title = ""
        strong = anchor.find(["strong", "b"])
        if strong is not None:
            title = strong.get_text(strip=True)
        if not title and img is not None:
            title = (img.get("alt") or img.get("title") or "").strip()
        if not title:
            title = text
            title = re.sub(r"^\s*\d{1,3}\s+", "", title)
            title = re.sub(r"[\d,]+\s*Watchers.*$", "", title, flags=re.IGNORECASE)
            title = re.sub(r"\b\d+(?:\.\d+)?\s*(?:·|•|-)?\s*$", "", title)
            title = title.strip(" ·•-")

        items.append(
            {
                "rank": rank,
                "ranked_value": rank,
                "title": title,
                "slug": slug,
                "id": _id_from_slug(slug),
                "rating": rating,
                "rating_value": _to_float(rating),
                "watchers": watchers,
                "watchers_value": _to_int(watchers),
                "watchers_count": _to_int(watchers),
                "image": _img_src(img),
                "url": _abs_url(anchor.get("href") or ""),
            }
        )
    items.sort(key=lambda entry: entry["rank"])
    return items


def parse_birthdays(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse homepage birthday people anchors.

    Rendered homepage (checked 2026-12-15) shows ``Name Nationality, age``
    (age sometimes absent) linking to ``/people/{id}-slug``.  Wrapper
    classes unverified; anchored on the people href + text pattern.
    De-duplicated by slug.
    """
    people_anchors = [
        anchor
        for anchor in soup.select("a[href]")
        if _people_slug_from_href(anchor.get("href"))
    ]
    if not people_anchors and not _homepage_recognisable(soup):
        raise _upstream_changed("homepage birthdays section")

    items: List[Dict[str, Any]] = []
    seen = set()
    for anchor in people_anchors:
        slug = _people_slug_from_href(anchor.get("href"))
        if slug in seen:
            continue
        text = anchor.get_text(" ", strip=True)
        strong = anchor.find(["strong", "b"])
        img = anchor.find("img")
        name = strong.get_text(strip=True) if strong is not None else ""
        if not name and img is not None:
            name = (img.get("alt") or img.get("title") or "").strip()
        # The tail after the name is "Nationality, age" (age optional).
        # Anchor on the known name prefix: a free regex over the whole text
        # would swallow the name into the nationality ("Shawn Dou Chinese").
        tail = text[len(name):].strip(" ,") if name and text.startswith(name) else ""
        if not tail:
            # No usable name prefix: only accept a known-nationality tail.
            known = re.search(
                r"\b(Chinese|Japanese|South Korean|North Korean|Thai|"
                r"Taiwanese|Filipino|Hong Kong|Singaporean|Malaysian|"
                r"Indonesian|Vietnamese|Indian|American|British)"
                r"(?:,\s*(\d{1,3}))?\s*$",
                text,
            )
            if known is None:
                continue
            nationality = known.group(1)
            age = _to_int(known.group(2))
            if not name:
                name = text[: known.start()].strip(" ,")
        else:
            tail_match = re.match(r"^([A-Z][A-Za-z ]+?)(?:,\s*(\d{1,3}))?$", tail)
            if tail_match is None:
                continue
            nationality = tail_match.group(1).strip()
            age = _to_int(tail_match.group(2))
        if not name or not nationality:
            continue
        seen.add(slug)
        items.append(
            {
                "name": name,
                "slug": slug,
                "people_id": _id_from_slug(slug),
                "nationality": nationality,
                "age": age,
                "image": _img_src(img),
                "url": _abs_url(anchor.get("href") or ""),
            }
        )
    return items


def parse_news(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Parse homepage news anchors (``news.mydramalist.com/article/...``).

    Rendered homepage (checked 2026-12-15) shows
    ``Category · N hours ago Title``; category is one of News / Editorials /
    Sponsored (sponsored kept, flagged via ``category``).  Wrapper classes
    unverified; anchored on the article href.  De-duplicated by URL.
    """
    anchors = soup.select("a[href*='news.mydramalist.com/article/']")
    if not anchors and not _homepage_recognisable(soup):
        raise _upstream_changed("homepage news section")

    items: List[Dict[str, Any]] = []
    seen = set()
    for anchor in anchors:
        url = (anchor.get("href") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        text = anchor.get_text(" ", strip=True)
        category: Optional[str] = None
        category_match = re.search(r"\b(News|Editorials?|Sponsored)\b", text)
        if category_match:
            category = category_match.group(1)
            if category == "Editorial":
                category = "Editorials"
        age_match = re.search(
            r"(\d+\s*(?:minute|hour|day|week|month)s?\s*ago|just now)",
            text,
            flags=re.IGNORECASE,
        )
        age_text = age_match.group(1) if age_match else ""
        img = anchor.find("img")
        strong = anchor.find(["strong", "b"])
        title = strong.get_text(strip=True) if strong is not None else ""
        if not title and img is not None:
            title = (img.get("alt") or img.get("title") or "").strip()
        if not title:
            title = text
            if category:
                title = title.replace(category, "", 1)
            if age_text:
                title = title.replace(age_text, "", 1)
            title = title.strip(" ·•-")
        items.append(
            {
                "title": title,
                "url": _abs_url(url) if url.startswith("/") else url,
                "image": _img_src(img),
                "category": category,
                "age_text": age_text,
            }
        )
    return items


