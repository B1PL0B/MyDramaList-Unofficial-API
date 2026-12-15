# MyDramaList Unofficial API

A serverless FastAPI-based web scraper for MyDramaList.com, designed for deployment on Vercel.

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2FB1PL0B%2FMyDramaList-Unofficial-API)

> **Note**: This project is inspired by [@tbdsux/kuryana](https://github.com/tbdsux/kuryana). Special thanks to [@tbdsux](https://github.com/tbdsux)!

> **Beta branch (v1.2.0-beta):** correctness, caching, typed responses, tests/CI, and new discovery endpoints. Existing endpoint paths and response fields are preserved; new fields and endpoints are additive. One intentional tightening: drama/people slugs must now match `{id}-{name}` format (title-only lookup no longer resolves — use `/api/search/q/{query}` first).

---

## 🚀 Features

- **20 Endpoints** — Search (titles + people, with advanced filters), details, cast, episodes (list / single / enriched-all with ranges), reviews, recommendations, people + photos, seasonal, lists, user watchlists, airing calendar, top airing, today's birthdays, latest news, plus health check
- **Verified responses** — the returned page's canonical ID is checked against the request; a bad slug returns 404 instead of silently serving the wrong title
- **Typed responses** — Pydantic response models; legacy string fields kept, numeric `*_value` fields added (`rating_value`, `year_value`, `votes_value`, …), `fetched_at` timestamps, pagination fields (`page`, `limit`, `has_next`)
- **Caching** — in-memory TTL cache per endpoint type (stampede-safe, stale-if-error) plus `Cache-Control: s-maxage` / `stale-while-revalidate` and `X-Cache: HIT|MISS` headers
- **Real rate limiting** — shared upstream concurrency limiter + minimum request interval, retries with jitter honouring `Retry-After`
- **Consistent errors** — every failure (validation, upstream 403/404/429/5xx, timeout, parser breakage) returns the same JSON envelope with a correct status code
- **Optional API key** — set `MDL_API_KEY` to lock `/api/*` behind an `x-api-key` header (health stays open)
- **Interactive Dashboards** — API docs UI (`/static/index.html`, with API-key field) and live drama calendar (`/static/calendar.html`); scraped content is HTML-escaped before rendering
- **Tests + CI** — pytest suite with HTML fixtures (no network), GitHub Actions on push/PR

---

## 📋 API Endpoints

### 🔍 Search

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/search/q/{query}` | Search titles. Query params: `page`, `limit` (1–100), and advanced filters `type_id`, `country_id`, `genre_id`, `tag_id`, `network_id`, `status_id`, `year_from`, `year_to`, `sort` (`relevance`/`popular`/`top`/`recently`), `order` (`asc`/`desc`) — these map to MyDramaList's own advanced-search IDs. |
| GET | `/api/search/people/{query}` | Search people by name. Params: `page`, `limit`. |

### 🎬 Drama

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/id/{slug}` | Full drama details — title, synopsis, genres, tags, directors, screenwriters, cast overview, rating/score/rank/popularity/watchers (legacy strings + typed values), etc. |
| GET | `/api/id/{slug}/cast` | Cast & crew grouped by role |
| GET | `/api/id/{slug}/reviews` | User reviews. Params: `page`, `limit`. |
| GET | `/api/id/{slug}/recs` | Recommendations with reasons and votes. Params: `max_pages` (1–10), `limit`. |

### 📺 Episodes

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/id/{slug}/episodes` | Episode list — number, title, air date |
| GET | `/api/id/{slug}/episodes/{n}` | **Single episode** — title, description, cover image, air date, rating, season |
| GET | `/api/id/{slug}/episodes/all` | **All episodes enriched**. Params: `from`, `to` (range, max span 100), `deadline` (seconds). Partial results with per-episode `error` instead of failing wholesale. |

### 👤 People & Lists

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/people/{people_id}` | Person details — biography, filmography, personal info |
| GET | `/api/people/{people_id}/photos` | Full-size gallery photos. Param: `limit` (1–60, default 12). |
| GET | `/api/seasonal/{year}/{quarter}` | Top dramas for a season (quarter: `1`=Winter `2`=Spring `3`=Summer `4`=Fall). Params: `page`, `limit`. |
| GET | `/api/list/{id}` | Items in a user-created public list. Params: `page`, `limit`. |
| GET | `/api/dramalist/{user_id}` | A user's public watchlist. Params: `page`, `limit`, `status` (`watching`/`completed`/`plan_to_watch`/`on_hold`/`dropped`). |

### 🧭 Discovery

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/calendar` | Currently airing dramas grouped by day (Monday–Sunday), with the ISO `dates` for each day and a `timezone` field per item. Optional `country` filter. |
| GET | `/api/top-airing` | Top airing shows from the MDL homepage — rank, rating, watchers. Param: `limit`. |
| GET | `/api/birthdays` | Today's birthdays from the MDL homepage. Param: `limit`. |
| GET | `/api/news` | Latest MDL news/editorial articles. Param: `limit`. |

### ⚙️ Utility

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Health check (always open, even with an API key set) |

> **Slug format**: `{id}-{drama-name}` — e.g., `58651-run-on`, `746993-my-demon`. People: `{id}-{name}` or bare numeric id. Invalid formats return `400` before any upstream request.

---

## 📊 Response Examples

### `GET /api/search/q/squid%20game`
```json
{
  "results": [
    {
      "title": "Squid Game",
      "slug": "40257-round-six",
      "year": "2021",
      "year_value": 2021,
      "image": "https://i.mydramalist.com/X6vkX_4s.jpg",
      "rating": "8.4",
      "rating_value": 8.4,
      "url": "https://mydramalist.com/40257-round-six"
    }
  ],
  "total": 20,
  "page": 1,
  "limit": 20,
  "has_next": true,
  "fetched_at": "2026-12-15T17:30:00+00:00"
}
```

### `GET /api/id/{slug}/episodes/all?from=1&to=4`
```json
{
  "episodes": [
    {
      "episode_number": "1",
      "episode_number_value": 1,
      "title": "Run On Episode 1",
      "air_date": "Dec 16, 2020",
      "description": "Ki Seon Gyeom notices bruises on Kim Woo Shik's body...",
      "image": "https://i.mydramalist.com/pRvkV_3m.jpg",
      "rating": "8.5",
      "rating_value": 8.5,
      "season": "1",
      "season_value": 1,
      "error": null
    }
  ],
  "total": 4,
  "partial": false,
  "fetched_at": "2026-12-15T17:30:00+00:00"
}
```

### Error Response (all errors, all endpoints)
```json
{
  "code": 404,
  "error": true,
  "description": "The requested resource was not found on MyDramaList."
}
```

| Code | Meaning |
|------|---------|
| 400 | Invalid parameter, or private list/watchlist |
| 401 | Missing/invalid `x-api-key` (only when `MDL_API_KEY` is set) |
| 404 | Resource not found, or canonical ID mismatch |
| 429 | MyDramaList is rate-limiting upstream requests |
| 502 | Upstream blocked/error, or MDL page structure changed (`upstream_changed`) |
| 500 | Internal server error |

---

## ⚙️ Configuration (environment variables)

| Variable | Default | Purpose |
|----------|---------|---------|
| `MDL_API_KEY` | unset (open) | Require `x-api-key` header on `/api/*` (health exempt) |
| `MDL_CORS_ORIGINS` | unset (no CORS) | Comma-separated origin allowlist for browser apps, e.g. `https://example.com` |
| `MDL_MAX_CONCURRENT` | `4` | Max simultaneous upstream requests |
| `MDL_MIN_INTERVAL_SECONDS` | `0.34` | Minimum interval between upstream request starts |
| `MDL_UPSTREAM_TIMEOUT` | `10` | Upstream request timeout (seconds) |
| `MDL_EPISODES_ALL_DEADLINE` | `25` | Overall deadline for `/episodes/all` (seconds) |
| `MDL_CACHE_TTL_<NAME>` | per endpoint | Override cache TTL, e.g. `MDL_CACHE_TTL_DETAILS=3600`, `MDL_CACHE_TTL_SEARCH=60`, `MDL_CACHE_TTL_CALENDAR=1800`. `0` disables. |
| `PORT` | `9000` | Local server port |

Cache defaults: search/people-search 5m, details/cast/person 6h, episodes/reviews/list 1h, episode/photos/recs/seasonal/birthdays 6–24h, dramalist/top-airing/news 30m, calendar 1h.

---

## 🛠️ Tech Stack

| Tool | Purpose |
|------|---------|
| Python 3.12 | Primary language |
| FastAPI + Pydantic v2 | Web framework, typed responses, auto `/docs` |
| BeautifulSoup4 | HTML parsing |
| curl_cffi | Anti-bot HTTP requests (browser impersonation) |
| Uvicorn | ASGI server |
| pytest + httpx (dev only) | Fixture-based tests, no network |

## 📁 Project Structure

```
project_root/
├── main.py              # FastAPI routes, cache layer, error handlers
├── scraper.py           # Upstream fetching (limiter/retries) + API methods
├── parsers.py           # HTML parsers (fixture-testable, no network)
├── models.py            # Pydantic response models
├── cache.py             # TTL cache (stampede-safe, stale-if-error)
├── validation.py        # Input patterns/validators
├── errors.py            # ScraperError + upstream status mapping
├── tests/               # pytest suite + synthetic HTML fixtures
├── requirements.txt     # Runtime dependencies
├── requirements-dev.txt # + pytest/httpx for tests
├── vercel.json          # Vercel serverless config
├── static/
│   ├── calendar.html    # Airing calendar dashboard UI
│   └── index.html       # Interactive API docs UI
└── README.md
```

## 🔧 Local Development

```bash
git clone https://github.com/B1PL0B/MyDramaList-Unofficial-API.git
cd MyDramaList-Unofficial-API
pip install -r requirements.txt
python -m uvicorn main:app --reload --port 9000
```

- Custom UI Docs: http://localhost:9000
- Airing Calendar UI: http://localhost:9000/static/calendar.html
- Swagger UI: http://localhost:9000/docs
- Health Check: http://localhost:9000/api/health

### Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Tests use synthetic HTML fixtures and a mocked fetch layer — no network, no MyDramaList traffic. CI runs the same suite on every push to `Beta`/`main` and on pull requests.

## 🚀 Vercel Deployment

```bash
npm i -g vercel
vercel --prod
```

Or use the one-click button at the top. Set `MDL_API_KEY` in the Vercel project environment if you don't want your deployment to be a public scrape proxy.

### Vercel Limits (Free Tier)
| Limit | Value |
|-------|-------|
| Max execution time | 10 s |
| Function size | 15 MB |
| Cold starts | Possible on first request |

> ⚠️ `/episodes/all` on a long drama can still exceed free-tier time. Use `from`/`to` ranges (e.g. 8 episodes per call) — partial results are returned with per-episode `error` fields rather than a timeout with nothing.

## 📝 License

MIT — see [LICENSE](LICENSE). Educational use; please respect MyDramaList.com's terms of service. This project is not affiliated with MyDramaList.com.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes and add/adjust fixture tests
4. Run `pytest -q`
5. Submit a pull request
