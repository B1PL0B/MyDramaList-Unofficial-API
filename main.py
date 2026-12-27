"""MyDramaList Unofficial API (Beta).

FastAPI application layer only: routing, validation, caching, auth and the
error envelope. All scraping/parsing lives in ``scraper.py``; response shapes
in ``models.py``; input rules in ``validation.py``; cache in ``cache.py``;
the shared exception type in ``errors.py``.
"""

import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional

from fastapi import FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from cache import TTLCache, ttl_from_env
from errors import ScraperError
from models import (
    BirthdaysResponse,
    CalendarResponse,
    CastResponse,
    DramaDetailsResponse,
    DramaListResponse,
    EpisodeDetailResponse,
    EpisodesAllResponse,
    EpisodesResponse,
    HealthResponse,
    NewsResponse,
    PeopleSearchResponse,
    PersonPhotosResponse,
    PersonResponse,
    RecommendationsResponse,
    ReviewsResponse,
    SearchResponse,
    SeasonalResponse,
    TopAiringResponse,
    UserDramaListResponse,
)
from scraper import MyDramaListScraper
from validation import (
    validate_episode_number,
    validate_list_id,
    validate_page_limit,
    validate_people_id,
    validate_seasonal,
    validate_slug,
    validate_user_id,
)

VERSION = "1.2.0-beta"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cache TTLs (seconds). Each is overridable via MDL_CACHE_TTL_<NAME>.
# ---------------------------------------------------------------------------
TTL_SEARCH = ttl_from_env("MDL_CACHE_TTL_SEARCH", 300)
TTL_PEOPLE_SEARCH = ttl_from_env("MDL_CACHE_TTL_PEOPLE_SEARCH", 300)
TTL_DETAILS = ttl_from_env("MDL_CACHE_TTL_DETAILS", 21600)
TTL_CAST = ttl_from_env("MDL_CACHE_TTL_CAST", 21600)
TTL_EPISODES = ttl_from_env("MDL_CACHE_TTL_EPISODES", 3600)
TTL_EPISODE = ttl_from_env("MDL_CACHE_TTL_EPISODE", 86400)
TTL_EPISODES_ALL = ttl_from_env("MDL_CACHE_TTL_EPISODES_ALL", 3600)
TTL_REVIEWS = ttl_from_env("MDL_CACHE_TTL_REVIEWS", 3600)
TTL_RECS = ttl_from_env("MDL_CACHE_TTL_RECS", 86400)
TTL_PERSON = ttl_from_env("MDL_CACHE_TTL_PERSON", 21600)
TTL_PHOTOS = ttl_from_env("MDL_CACHE_TTL_PHOTOS", 86400)
TTL_SEASONAL = ttl_from_env("MDL_CACHE_TTL_SEASONAL", 86400)
TTL_LIST = ttl_from_env("MDL_CACHE_TTL_LIST", 3600)
TTL_DRAMALIST = ttl_from_env("MDL_CACHE_TTL_DRAMALIST", 1800)
TTL_CALENDAR = ttl_from_env("MDL_CACHE_TTL_CALENDAR", 3600)
TTL_TOP_AIRING = ttl_from_env("MDL_CACHE_TTL_TOP_AIRING", 1800)
TTL_BIRTHDAYS = ttl_from_env("MDL_CACHE_TTL_BIRTHDAYS", 21600)
TTL_NEWS = ttl_from_env("MDL_CACHE_TTL_NEWS", 1800)

cache = TTLCache()
scraper = MyDramaListScraper()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await scraper.close()


tags_metadata = [
    {
        "name": "Search",
        "description": "Search for dramas and people by name, with filters and pagination.",
    },
    {
        "name": "Drama",
        "description": "Get full drama details, cast, reviews, and recommendations.",
    },
    {
        "name": "Episodes",
        "description": (
            "Episode data at three levels of detail:\n\n"
            "- **`/episodes`** — list (title + air date)\n"
            "- **`/episodes/{n}`** — single episode: description, cover image, rating, season\n"
            "- **`/episodes/all`** — all episodes enriched concurrently "
            "(supports `from` / `to` / `deadline`)"
        ),
    },
    {
        "name": "People & Lists",
        "description": "Person profiles and photos, seasonal charts, user-created lists, and watchlists.",
    },
    {
        "name": "Calendar",
        "description": "Currently airing dramas grouped by day of the week.",
    },
    {
        "name": "Discovery",
        "description": "Homepage discovery feeds: top airing dramas, today's birthdays, and latest news.",
    },
    {
        "name": "Utility",
        "description": "Health check and diagnostics.",
    },
]

app = FastAPI(
    title="MyDramaList Unofficial API",
    description="""
## MyDramaList Unofficial Scraper API — Beta

An unofficial REST API that scrapes public data from [MyDramaList.com](https://mydramalist.com).
Built with **FastAPI + BeautifulSoup4 + curl_cffi** for browser-impersonated requests.

> **Slug format**: `{id}-{drama-name}`, e.g. `58651-run-on`, `746993-my-demon`.
> People use the same shape, e.g. `14472-song-kang`. Invalid identifiers are
> rejected with `400` before any upstream request is made.

---

### 📺 Episodes — 3 levels of detail

| Endpoint | Data returned |
|----------|--------------|
| `/api/id/{slug}/episodes` | Episode list (number, title, air date) |
| `/api/id/{slug}/episodes/{n}` | Single episode: **description, cover image**, rating, season |
| `/api/id/{slug}/episodes/all` | All episodes with full details (concurrent fetching; `from`, `to`, `deadline` params) |

### 🔎 Search, pagination & discovery

- `/api/search/q/{query}` supports `page`, `limit` and filters
  (`type_id`, `country_id`, `genre_id`, `tag_id`, `network_id`, `status_id`,
  `year_from`, `year_to`, `sort`, `order`).
- `/api/search/people/{query}` searches people.
- Discovery feeds: `/api/top-airing`, `/api/birthdays`, `/api/news`.

### 🗄️ Caching

Responses are cached in-process (stale-if-error) and carry `X-Cache`
(`HIT`/`MISS`), `X-Cache-Age` and `Cache-Control` headers. TTLs are
configurable per endpoint via `MDL_CACHE_TTL_<NAME>` environment variables.

### 🔐 Optional API key

If the deployment sets `MDL_API_KEY`, `/api/*` requires an `x-api-key`
header (`/api/health` stays open). CORS is off unless `MDL_CORS_ORIGINS`
lists allowed origins.

### 🔴 Error format

Every error uses the same envelope:

```json
{ "code": 404, "error": true, "description": "The requested resource was not found on MyDramaList." }
```
""",
    version=VERSION,
    openapi_tags=tags_metadata,
    lifespan=lifespan,
    license_info={"name": "MIT"},
    contact={"name": "GitHub", "url": "https://github.com/B1PL0B/MyDramaList-Unofficial-API"},
)

# Mount static files only when the directory ships with the deployment, so
# importing this module (tests, tooling) never fails on a missing folder.
STATIC_DIR = Path(__file__).resolve().parent / "static"
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# --- Optional API key ------------------------------------------------------
# A self-hosted deployment is a public URL, and every request it serves costs
# the owner a scrape against MyDramaList. Setting MDL_API_KEY in the
# environment locks /api/* behind an `x-api-key` header.
#
# If MDL_API_KEY is unset the guard is a no-op, so existing deployments (and
# anyone running this locally) keep working exactly as before — the lock is
# opt-in, not a breaking change.
#
# /api/health stays open on purpose: uptime checks shouldn't need a secret,
# and it reveals nothing.
API_KEY = os.environ.get("MDL_API_KEY", "").strip()
OPEN_PATHS = {"/api/health"}


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    path = request.url.path
    if (
        API_KEY
        and request.method != "OPTIONS"
        and path.startswith("/api/")
        and path not in OPEN_PATHS
    ):
        supplied = request.headers.get("x-api-key", "")
        # compare_digest: don't leak the key one byte at a time via timing.
        if not hmac.compare_digest(supplied, API_KEY):
            return JSONResponse(
                status_code=401,
                content={
                    "code": 401,
                    "error": True,
                    "description": "Missing or invalid x-api-key header",
                },
            )
    return await call_next(request)


# --- Optional CORS ---------------------------------------------------------
# Off by default. MDL_CORS_ORIGINS is a comma-separated allowlist of origins;
# when set, those origins may call the API with GET from a browser.
_cors_origins = [
    origin.strip()
    for origin in os.environ.get("MDL_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET"],
        allow_headers=["x-api-key", "content-type"],
    )


# ---------------------------------------------------------------------------
# Error envelope: {"code": <status>, "error": true, "description": "..."}
# ---------------------------------------------------------------------------
def _envelope(status_code: int, description: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": status_code, "error": True, "description": description},
    )


@app.exception_handler(ScraperError)
async def scraper_error_handler(request: Request, exc: ScraperError):
    description = exc.detail or exc.suggested_action or exc.error_type
    return _envelope(exc.status_code, description)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    if isinstance(detail, dict):
        description = str(
            detail.get("description") or detail.get("detail") or detail
        )
    elif detail:
        description = str(detail)
    else:
        description = "Request failed"
    return _envelope(exc.status_code, description)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", "invalid value"))
        parts.append(f"{location}: {message}" if location else message)
    description = "Invalid request: " + "; ".join(parts) if parts else "Invalid request"
    return _envelope(400, description)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    # Log the real failure server-side; never leak internals to the caller.
    logger.exception("Unhandled error while serving %s", request.url.path)
    return _envelope(500, "Internal server error")


# ---------------------------------------------------------------------------
# Cache plumbing
# ---------------------------------------------------------------------------
def _make_factory(func: Callable[..., Awaitable[Any]], *args: Any) -> Callable[[], Awaitable[Any]]:
    async def fetch() -> Any:
        return await func(*args)

    return fetch


def _cache_key(name: str, *parts: Any) -> str:
    return name + ":" + ":".join(repr(part) for part in parts)


async def cached(
    response: Response,
    key: str,
    ttl: float,
    factory: Callable[[], Awaitable[Any]],
) -> Any:
    data, hit, age = await cache.get_or_fetch(key, ttl, factory)
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    response.headers["X-Cache-Age"] = str(int(age))
    visibility = "private" if API_KEY else "public"
    cache_control = (
        f"{visibility}, s-maxage={int(ttl)}, "
        f"stale-while-revalidate={int(ttl // 2)}"
    )
    response.headers["Cache-Control"] = cache_control
    # Vercel's CDN honours these even when it rewrites Cache-Control on
    # function responses (observed live: s-maxage was stripped).
    response.headers["CDN-Cache-Control"] = cache_control
    response.headers["Vercel-CDN-Cache-Control"] = cache_control
    return data


# Validators raise ScraperError(400) on bad input; when they also return a
# normalised value, prefer it, otherwise keep the caller's original.
def _checked_str(value: str, result: Any) -> str:
    return result if type(result) is str and result else value


def _checked_int(value: int, result: Any) -> int:
    return result if type(result) is int else value


def _check_page_limit(page: int, limit: int) -> Any:
    result = validate_page_limit(page, limit)
    if isinstance(result, (tuple, list)) and len(result) == 2:
        return int(result[0]), int(result[1])
    return page, limit


def _check_query(query: str) -> str:
    cleaned = query.strip()
    if not cleaned:
        raise ScraperError(400, "invalid_query", "Search query must not be empty.")
    return cleaned


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
async def root():
    """Serve the static docs + calendar page at the root URL (no redirect)."""
    index = STATIC_DIR / "index.html"
    if index.is_file():
        return FileResponse(index, media_type="text/html")
    return JSONResponse(
        {"status": "ok", "message": "MyDramaList Unofficial API", "docs": "/api/health"}
    )


@app.get(
    "/api/search/q/{query}",
    tags=["Search"],
    summary="Search dramas",
    description=(
        "Search MyDramaList by title. Supports `page`/`limit` pagination and "
        "filters: `type_id`, `country_id`, `genre_id`, `tag_id`, `network_id`, "
        "`status_id`, `year_from`, `year_to`, `sort`, `order`."
    ),
    response_model=SearchResponse,
)
async def search_dramas(
    query: str,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=20, ge=1, le=50),
    type_id: Optional[int] = Query(default=None, ge=1),
    country_id: Optional[int] = Query(default=None, ge=1),
    genre_id: Optional[int] = Query(default=None, ge=1),
    tag_id: Optional[int] = Query(default=None, ge=1),
    network_id: Optional[int] = Query(default=None, ge=1),
    status_id: Optional[int] = Query(default=None, ge=1),
    year_from: Optional[int] = Query(default=None, ge=1900, le=2100),
    year_to: Optional[int] = Query(default=None, ge=1900, le=2100),
    sort: Optional[str] = Query(default=None),
    order: Optional[str] = Query(default=None),
):
    """Search for dramas by title query."""
    query = _check_query(query)
    page, limit = _check_page_limit(page, limit)
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ScraperError(
            400, "invalid_range", "year_from must not be greater than year_to."
        )
    filters: Dict[str, Any] = {}
    for name, value in (
        ("type_id", type_id),
        ("country_id", country_id),
        ("genre_id", genre_id),
        ("tag_id", tag_id),
        ("network_id", network_id),
        ("status_id", status_id),
        ("year_from", year_from),
        ("year_to", year_to),
        ("sort", sort),
        ("order", order),
    ):
        if value is not None:
            filters[name] = value
    logger.info("Searching dramas for: %s (page=%s, limit=%s)", query, page, limit)
    return await cached(
        response,
        _cache_key("search", query, page, limit, tuple(sorted(filters.items()))),
        TTL_SEARCH,
        _make_factory(scraper.search_dramas, query, page, limit, filters),
    )


@app.get(
    "/api/search/people/{query}",
    tags=["Search"],
    summary="Search people",
    description="Search MyDramaList people (actors, directors, crew) by name.",
    response_model=PeopleSearchResponse,
)
async def search_people(
    query: str,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=20, ge=1, le=50),
):
    """Search for people by name query."""
    query = _check_query(query)
    page, limit = _check_page_limit(page, limit)
    logger.info("Searching people for: %s (page=%s, limit=%s)", query, page, limit)
    return await cached(
        response,
        _cache_key("people_search", query, page, limit),
        TTL_PEOPLE_SEARCH,
        _make_factory(scraper.search_people, query, page, limit),
    )


@app.get(
    "/api/id/{slug}",
    tags=["Drama"],
    summary="Get drama details",
    description="Get full details for a drama by its slug (e.g. `58651-run-on`). Includes title, synopsis, genres, cast overview, rating, year, and more.",
    response_model=DramaDetailsResponse,
)
async def get_drama_details(slug: str, response: Response):
    """Get drama details by slug."""
    slug = _checked_str(slug, validate_slug(slug))
    logger.info("Getting drama details for: %s", slug)
    return await cached(
        response,
        _cache_key("details", slug),
        TTL_DETAILS,
        _make_factory(scraper.get_drama_details, slug),
    )


@app.get(
    "/api/id/{slug}/cast",
    tags=["Drama"],
    summary="Get cast & crew",
    description="Returns cast and crew grouped by role (Main Role, Support Role, Guest Role, Director, Screenwriter, etc.).",
    response_model=CastResponse,
)
async def get_drama_cast(slug: str, response: Response):
    """Get cast and crew for a drama."""
    slug = _checked_str(slug, validate_slug(slug))
    logger.info("Getting cast for: %s", slug)
    return await cached(
        response,
        _cache_key("cast", slug),
        TTL_CAST,
        _make_factory(scraper.get_drama_cast, slug),
    )


@app.get(
    "/api/id/{slug}/episodes",
    tags=["Episodes"],
    summary="Get episode list",
    description="Returns the full episode list for a drama: episode number, title, and air date. No per-episode page visits — fast.",
    response_model=EpisodesResponse,
)
async def get_drama_episodes(slug: str, response: Response):
    """Get episode list (number, title, air date) for a drama."""
    slug = _checked_str(slug, validate_slug(slug))
    logger.info("Getting episodes for: %s", slug)
    return await cached(
        response,
        _cache_key("episodes", slug),
        TTL_EPISODES,
        _make_factory(scraper.get_drama_episodes, slug),
    )


# NOTE: /episodes/all MUST be declared before /episodes/{episode_number},
# otherwise "all" would be captured by the episode_number path parameter.
@app.get(
    "/api/id/{slug}/episodes/all",
    tags=["Episodes"],
    summary="Get all episodes enriched",
    description=(
        "Fetches the episode list then **concurrently visits each episode page** "
        "to retrieve description, cover image, rating, and season for every "
        "episode. Use `from`/`to` to bound the range and `deadline` (seconds) "
        "to cap how long enrichment may run."
    ),
    response_model=EpisodesAllResponse,
)
async def get_drama_episodes_all(
    slug: str,
    response: Response,
    ep_from: Optional[int] = Query(default=None, alias="from", ge=1),
    ep_to: Optional[int] = Query(default=None, alias="to", ge=1),
    deadline: Optional[float] = Query(default=None, gt=0, le=300),
):
    """Get all episodes with full details — description, cover image, rating, season."""
    slug = _checked_str(slug, validate_slug(slug))
    if ep_from is not None:
        ep_from = _checked_int(ep_from, validate_episode_number(ep_from))
    if ep_to is not None:
        ep_to = _checked_int(ep_to, validate_episode_number(ep_to))
    if ep_from is not None and ep_to is not None and ep_from > ep_to:
        raise ScraperError(
            400, "invalid_range", "from must not be greater than to."
        )
    logger.info(
        "Getting all episode details for: %s (from=%s, to=%s, deadline=%s)",
        slug,
        ep_from,
        ep_to,
        deadline,
    )
    return await cached(
        response,
        _cache_key("episodes_all", slug, ep_from, ep_to, deadline),
        TTL_EPISODES_ALL,
        _make_factory(scraper.get_drama_episodes_all, slug, ep_from, ep_to, deadline),
    )


@app.get(
    "/api/id/{slug}/episodes/{episode_number}",
    tags=["Episodes"],
    summary="Get single episode details",
    description="Visits `/{slug}/episode/{n}` on MyDramaList and returns: **title, description, cover image, air date, rating, season**. One extra HTTP request per call.",
    response_model=EpisodeDetailResponse,
)
async def get_episode_details(slug: str, episode_number: int, response: Response):
    """Get full details for a single episode by number."""
    slug = _checked_str(slug, validate_slug(slug))
    episode_number = _checked_int(
        episode_number, validate_episode_number(episode_number)
    )
    logger.info("Getting episode %s details for: %s", episode_number, slug)
    return await cached(
        response,
        _cache_key("episode", slug, episode_number),
        TTL_EPISODE,
        _make_factory(scraper.get_episode_details, slug, episode_number),
    )


@app.get(
    "/api/id/{slug}/reviews",
    tags=["Drama"],
    summary="Get reviews",
    description="Returns user reviews for a drama, including review text, overall score, story/acting/music/rewatch scores, author, and date. Supports `page`/`limit`.",
    response_model=ReviewsResponse,
)
async def get_drama_reviews(
    slug: str,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=10, ge=1, le=50),
):
    """Get user reviews for a drama."""
    slug = _checked_str(slug, validate_slug(slug))
    page, limit = _check_page_limit(page, limit)
    logger.info("Getting reviews for: %s (page=%s, limit=%s)", slug, page, limit)
    return await cached(
        response,
        _cache_key("reviews", slug, page, limit),
        TTL_REVIEWS,
        _make_factory(scraper.get_drama_reviews, slug, page, limit),
    )


@app.get(
    "/api/id/{slug}/recs",
    tags=["Drama"],
    summary="Get recommendations",
    description="Returns drama recommendations for a given drama, including the recommended title, reasons given by users, vote count, and recommender username. `max_pages` bounds upstream pagination; `limit` bounds the result count.",
    response_model=RecommendationsResponse,
)
async def get_drama_recommendations(
    slug: str,
    response: Response,
    max_pages: int = Query(default=5, ge=1, le=10),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Get drama recommendations with reasons and votes."""
    slug = _checked_str(slug, validate_slug(slug))
    logger.info(
        "Getting recommendations for: %s (max_pages=%s, limit=%s)",
        slug,
        max_pages,
        limit,
    )
    return await cached(
        response,
        _cache_key("recs", slug, max_pages, limit),
        TTL_RECS,
        _make_factory(scraper.get_drama_recommendations, slug, max_pages, limit),
    )


@app.get(
    "/api/people/{people_id}",
    tags=["People & Lists"],
    summary="Get person details",
    description="Returns biography, birthday, nationality, filmography, and social links for an actor/director/crew member. Use the slug from their MDL profile URL (e.g. `14472-song-kang`).",
    response_model=PersonResponse,
)
async def get_person_details(people_id: str, response: Response):
    """Get person details by slug (e.g. 14472-song-kang)."""
    people_id = _checked_str(people_id, validate_people_id(people_id))
    logger.info("Getting person details for: %s", people_id)
    return await cached(
        response,
        _cache_key("person", people_id),
        TTL_PERSON,
        _make_factory(scraper.get_person_details, people_id),
    )


@app.get(
    "/api/people/{people_id}/photos",
    tags=["People & Lists"],
    summary="Get person photos",
    description="Returns up to `limit` (default 12, clamped to 1–60) full-size photos from a person's photo gallery, each with its thumbnail and gallery page URL.",
    response_model=PersonPhotosResponse,
)
async def get_person_photos(people_id: str, response: Response, limit: int = 12):
    """Get a person's gallery photos by slug (e.g. 15843-li-yu-jie)."""
    people_id = _checked_str(people_id, validate_people_id(people_id))
    # Clamp: `limit` is user input and each photo is only a URL, but an
    # unbounded value invites a caller to ask for a person's entire gallery.
    limit = max(1, min(limit, 60))
    logger.info("Getting person photos for: %s (limit=%s)", people_id, limit)
    return await cached(
        response,
        _cache_key("photos", people_id, limit),
        TTL_PHOTOS,
        _make_factory(scraper.get_person_photos, people_id, limit),
    )


@app.get(
    "/api/seasonal/{year}/{quarter}",
    tags=["People & Lists"],
    summary="Get seasonal dramas",
    description="Returns the top dramas for a specific year and quarter. Quarter values: `1`=Winter, `2`=Spring, `3`=Summer, `4`=Fall. Example: `/api/seasonal/2023/4`. Supports `page`/`limit`.",
    response_model=SeasonalResponse,
)
async def get_seasonal_dramas(
    year: int,
    quarter: int,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=20, ge=1, le=50),
):
    """Get top dramas for a year and quarter (1=Winter, 2=Spring, 3=Summer, 4=Fall)."""
    seasonal_result = validate_seasonal(year, quarter)
    if isinstance(seasonal_result, (tuple, list)) and len(seasonal_result) == 2:
        year, quarter = int(seasonal_result[0]), int(seasonal_result[1])
    page, limit = _check_page_limit(page, limit)
    logger.info(
        "Getting seasonal dramas for: %s Q%s (page=%s, limit=%s)",
        year,
        quarter,
        page,
        limit,
    )
    return await cached(
        response,
        _cache_key("seasonal", year, quarter, page, limit),
        TTL_SEASONAL,
        _make_factory(scraper.get_seasonal_dramas, year, quarter, page, limit),
    )


@app.get(
    "/api/list/{list_id}",
    tags=["People & Lists"],
    summary="Get drama list",
    description="Returns dramas in a user-created public MDL list. Returns 400 if the list is private. Use the numeric list ID from the MDL list URL. Supports `page`/`limit`.",
    response_model=DramaListResponse,
)
async def get_drama_list(
    list_id: str,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=50, ge=1, le=100),
):
    """Get dramas in a public MDL list by list ID."""
    list_id = _checked_str(list_id, validate_list_id(list_id))
    page, limit = _check_page_limit(page, limit)
    logger.info("Getting drama list: %s (page=%s, limit=%s)", list_id, page, limit)
    return await cached(
        response,
        _cache_key("list", list_id, page, limit),
        TTL_LIST,
        _make_factory(scraper.get_drama_list, list_id, page, limit),
    )


@app.get(
    "/api/dramalist/{user_id}",
    tags=["People & Lists"],
    summary="Get user watchlist",
    description="Returns a user's public drama watchlist. Returns 400 if the watchlist is private. Use the MDL username or user ID. Supports `page`/`limit` and an optional `status` filter.",
    response_model=UserDramaListResponse,
)
async def get_user_drama_list(
    user_id: str,
    response: Response,
    page: int = Query(default=1, ge=1, le=100),
    limit: int = Query(default=50, ge=1, le=100),
    status: Optional[str] = Query(default=None),
):
    """Get a user's public watchlist by user ID or username."""
    user_id = _checked_str(user_id, validate_user_id(user_id))
    page, limit = _check_page_limit(page, limit)
    status = status.strip().lower() if status and status.strip() else None
    logger.info(
        "Getting user drama list for: %s (page=%s, limit=%s, status=%s)",
        user_id,
        page,
        limit,
        status,
    )
    return await cached(
        response,
        _cache_key("dramalist", user_id, page, limit, status),
        TTL_DRAMALIST,
        _make_factory(scraper.get_user_drama_list, user_id, page, limit, status),
    )


@app.get(
    "/api/calendar",
    tags=["Calendar"],
    summary="Get airing calendar",
    description="Returns currently airing dramas grouped by day of the week (Monday-Sunday). Optional `country` filter.",
    response_model=CalendarResponse,
)
async def get_airing_calendar(
    response: Response,
    country: Optional[str] = Query(default=None),
):
    """Get currently airing dramas from the calendar."""
    country = country.strip() if country and country.strip() else None
    logger.info("Getting airing calendar (country=%s)", country)
    return await cached(
        response,
        _cache_key("calendar", country),
        TTL_CALENDAR,
        _make_factory(scraper.get_airing_calendar, country),
    )


@app.get(
    "/api/top-airing",
    tags=["Discovery"],
    summary="Get top airing dramas",
    description="Returns the homepage Top Airing chart, including watcher counts where available.",
    response_model=TopAiringResponse,
)
async def get_top_airing(
    response: Response,
    limit: int = Query(default=10, ge=1, le=50),
):
    """Get top airing dramas."""
    _, limit = _check_page_limit(1, limit)
    logger.info("Getting top airing dramas (limit=%s)", limit)
    return await cached(
        response,
        _cache_key("top_airing", limit),
        TTL_TOP_AIRING,
        _make_factory(scraper.get_top_airing, limit),
    )


@app.get(
    "/api/birthdays",
    tags=["Discovery"],
    summary="Get today's birthdays",
    description="Returns people with a birthday today, as listed on the MyDramaList homepage.",
    response_model=BirthdaysResponse,
)
async def get_birthdays(
    response: Response,
    limit: int = Query(default=10, ge=1, le=50),
):
    """Get today's birthdays."""
    _, limit = _check_page_limit(1, limit)
    logger.info("Getting birthdays (limit=%s)", limit)
    return await cached(
        response,
        _cache_key("birthdays", limit),
        TTL_BIRTHDAYS,
        _make_factory(scraper.get_birthdays, limit),
    )


@app.get(
    "/api/news",
    tags=["Discovery"],
    summary="Get latest news",
    description="Returns the latest MyDramaList news articles from the homepage.",
    response_model=NewsResponse,
)
async def get_news(
    response: Response,
    limit: int = Query(default=10, ge=1, le=50),
):
    """Get latest news."""
    _, limit = _check_page_limit(1, limit)
    logger.info("Getting news (limit=%s)", limit)
    return await cached(
        response,
        _cache_key("news", limit),
        TTL_NEWS,
        _make_factory(scraper.get_news, limit),
    )


@app.get(
    "/api/health",
    tags=["Utility"],
    summary="Health check",
    response_model=HealthResponse,
)
async def health_check():
    """Returns healthy status if the API is running."""
    return {
        "status": "healthy",
        "version": VERSION,
        "message": "MyDramaList Unofficial API is running",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "9000")))
