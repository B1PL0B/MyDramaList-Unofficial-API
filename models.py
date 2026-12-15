"""Pydantic v2 response models for the MyDramaList scraper API.

Compatibility rules these models follow:

- **Legacy fields keep their names and types.** Scraped values that were
  historically strings (``year``, ``rating``, ``episode_number``,
  ``votes``, ``episodes``, ``ranked``, ...) stay strings, defaulting to
  ``""`` when MyDramaList does not provide them.
- **Typed companions are additive.** Where a numeric interpretation is
  useful, a ``*_value`` / ``*_count`` field carries it as an
  ``Optional[int]`` / ``Optional[float]`` defaulting to ``None`` when the
  legacy string cannot be parsed. Existing clients reading the legacy
  field are unaffected.
- **Every field has a default**, so a partial dict from the scraper (a
  page missing its sidebar, a review without sub-scores, ...) still
  validates instead of failing the whole response.
- **Extra fields are allowed** (``extra="allow"``), so new scraper output
  reaches clients even before it is promoted to a declared field here.

List responses share envelope fields: ``total``, ``page``, ``limit``,
``has_next``, ``fetched_at`` (ISO-8601 UTC timestamp of the scrape, or
``None``) and, where sensible, ``url`` (the upstream page scraped).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    """Base model: tolerate unknown fields from the scraper."""

    model_config = ConfigDict(extra="allow")


class _Envelope(_Base):
    """Pagination / provenance fields shared by list responses."""

    total: int = 0
    page: int = 1
    limit: Optional[int] = None
    has_next: bool = False
    fetched_at: Optional[str] = None
    url: Optional[str] = None


# ---------------------------------------------------------------------------
# Item models
# ---------------------------------------------------------------------------


class SearchResultItem(_Base):
    """One drama/movie from search, seasonal, or similar title lists."""

    title: str = ""
    slug: str = ""
    year: str = ""
    year_value: Optional[int] = None
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    url: str = ""
    type: str = ""
    country: str = ""
    episodes: str = ""
    episodes_count: Optional[int] = None
    rank: Optional[int] = None


class PersonSearchItem(_Base):
    """One person from people search."""

    name: str = ""
    id: str = ""
    people_id: Optional[str] = None
    slug: str = ""
    image: str = ""
    image_full: str = ""
    url: str = ""
    profile_url: str = ""
    nationality: Optional[str] = None
    birthday: str = ""
    age: Optional[int] = None
    biography: str = ""


class CastMember(_Base):
    """One cast or crew member, in a cast list or a cast overview."""

    name: str = ""
    character: str = ""
    role: str = ""
    image: str = ""
    profile_url: str = ""
    url: str = ""
    id: str = ""
    people_id: Optional[str] = None
    nationality: Optional[str] = None
    age: Optional[int] = None


class EpisodeItem(_Base):
    """One episode from an episode list (number, title, air date)."""

    episode_number: str = ""
    episode_number_value: Optional[int] = None
    title: str = ""
    air_date: str = ""
    description: str = ""
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    season: str = ""
    season_value: Optional[int] = None
    url: str = ""
    # Per-episode failure message when enrichment of this episode failed
    # but the rest of the list succeeded; None on success.
    error: Optional[str] = None


class EpisodeDetail(_Base):
    """Full detail for a single episode, including its description."""

    slug: str = ""
    episode_number: str = ""
    episode_number_value: Optional[int] = None
    title: str = ""
    description: str = ""
    image: str = ""
    air_date: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    season: str = ""
    season_value: Optional[int] = None
    url: str = ""
    error: Optional[str] = None


class ReviewItem(_Base):
    """One user review, with optional story/acting/music/rewatch scores."""

    author: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    content: str = ""
    date: str = ""
    title: str = ""
    url: str = ""
    story_score: Optional[float] = None
    acting_score: Optional[float] = None
    music_score: Optional[float] = None
    rewatch_score: Optional[float] = None


class RecommendationItem(_Base):
    """One recommended title, with the reasons users gave for it."""

    title: str = ""
    slug: str = ""
    year: str = ""
    year_value: Optional[int] = None
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    url: str = ""
    reasons: List[str] = Field(default_factory=list)
    recommended_by: str = ""
    votes: str = ""
    votes_value: Optional[int] = None


class PhotoItem(_Base):
    """One photo from a person's gallery."""

    image: str = ""
    image_full: str = ""
    thumbnail: str = ""
    page: str = ""
    url: str = ""


class SeasonalItem(SearchResultItem):
    """One title from a seasonal chart (same shape as a search result)."""


class ListItem(_Base):
    """One title in a user-created public list."""

    title: str = ""
    slug: str = ""
    year: str = ""
    year_value: Optional[int] = None
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    url: str = ""
    description: str = ""
    type: str = ""
    country: str = ""
    episodes: str = ""
    episodes_count: Optional[int] = None
    rank: Optional[int] = None


class WatchlistItem(_Base):
    """One title in a user's watchlist, with its watching status."""

    title: str = ""
    slug: str = ""
    year: str = ""
    year_value: Optional[int] = None
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    url: str = ""
    status: str = ""
    type: str = ""
    country: str = ""
    episodes: str = ""
    episodes_count: Optional[int] = None
    rank: Optional[int] = None


class CalendarItem(_Base):
    """One currently-airing title on a given calendar day."""

    title: str = ""
    slug: str = ""
    url: str = ""
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    episode: str = ""
    episode_number_value: Optional[int] = None
    air_date: str = ""
    air_time: str = ""
    # Timezone the air_time is expressed in, as labelled by MDL
    # (e.g. "KST"); empty when the page does not state one.
    timezone: str = ""
    network: str = ""
    country: str = ""
    type: str = ""
    year: str = ""
    year_value: Optional[int] = None


class TopAiringItem(_Base):
    """One title from the top-airing chart."""

    rank: Optional[int] = None
    title: str = ""
    slug: str = ""
    year: str = ""
    year_value: Optional[int] = None
    image: str = ""
    rating: str = ""
    rating_value: Optional[float] = None
    url: str = ""
    watchers: str = ""
    watchers_value: Optional[int] = None
    watchers_count: Optional[int] = None
    network: str = ""
    episode: str = ""
    episode_number_value: Optional[int] = None
    air_time: str = ""
    timezone: str = ""
    country: str = ""
    type: str = ""


class BirthdayItem(_Base):
    """One person whose birthday falls on the requested date."""

    name: str = ""
    id: str = ""
    people_id: Optional[str] = None
    slug: str = ""
    image: str = ""
    image_full: str = ""
    url: str = ""
    profile_url: str = ""
    birthday: str = ""
    age: Optional[int] = None
    nationality: Optional[str] = None


class NewsItem(_Base):
    """One news article headline."""

    title: str = ""
    slug: str = ""
    id: str = ""
    url: str = ""
    image: str = ""
    description: str = ""
    author: str = ""
    date: str = ""
    category: str = ""


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class SearchResponse(_Envelope):
    """Title search results."""

    query: str = ""
    results: List[SearchResultItem] = Field(default_factory=list)


class PeopleSearchResponse(_Envelope):
    """People search results."""

    query: str = ""
    results: List[PersonSearchItem] = Field(default_factory=list)


class DramaDetailsResponse(_Base):
    """Full details for one drama/movie (flat, as historically returned)."""

    slug: str = ""
    id: str = ""
    url: str = ""
    title: str = ""
    native_title: str = ""
    also_known_as: List[str] = Field(default_factory=list)
    image: str = ""
    synopsis: str = ""
    type: str = ""
    country: str = ""
    year: str = ""
    year_value: Optional[int] = None
    episodes: str = ""
    episodes_count: Optional[int] = None
    aired: str = ""
    aired_on: str = ""
    original_network: str = ""
    network: str = ""
    duration: str = ""
    content_rating: str = ""
    genres: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    rating: str = ""
    rating_value: Optional[float] = None
    score_details: str = ""
    score_value: Optional[float] = None
    score_votes: Optional[int] = None
    ranked: str = ""
    ranked_value: Optional[int] = None
    popularity: str = ""
    popularity_value: Optional[int] = None
    watchers: str = ""
    watchers_value: Optional[int] = None
    watchers_count: Optional[int] = None
    directors: List[Dict[str, Any]] = Field(default_factory=list)
    screenwriters: List[Dict[str, Any]] = Field(default_factory=list)
    cast_overview: List[CastMember] = Field(default_factory=list)
    fetched_at: Optional[str] = None


class CastResponse(_Envelope):
    """Cast and crew grouped by role (Main Role, Support Role, ...)."""

    slug: str = ""
    title: str = ""
    cast: Dict[str, List[CastMember]] = Field(default_factory=dict)
    directors: List[Dict[str, Any]] = Field(default_factory=list)
    screenwriters: List[Dict[str, Any]] = Field(default_factory=list)


class EpisodesResponse(_Envelope):
    """Episode list for one title."""

    slug: str = ""
    episodes: List[EpisodeItem] = Field(default_factory=list)


class EpisodesAllResponse(_Envelope):
    """All episodes enriched with per-episode detail.

    ``partial`` is true when at least one episode could not be enriched
    (those episodes carry an ``error`` message); the rest of the list is
    still returned.
    """

    slug: str = ""
    episodes: List[EpisodeDetail] = Field(default_factory=list)
    partial: bool = False


class EpisodeDetailResponse(EpisodeDetail):
    """Single-episode detail plus response envelope fields."""

    total: int = 0
    page: int = 1
    limit: Optional[int] = None
    has_next: bool = False
    fetched_at: Optional[str] = None


class ReviewsResponse(_Envelope):
    """User reviews for one title."""

    slug: str = ""
    reviews: List[ReviewItem] = Field(default_factory=list)


class RecommendationsResponse(_Envelope):
    """Recommendations for one title, possibly across several pages."""

    slug: str = ""
    recommendations: List[RecommendationItem] = Field(default_factory=list)
    pages_fetched: Optional[int] = None


class PersonResponse(_Base):
    """Full profile for one person (flat, as historically returned).

    ``personal_info`` maps sidebar labels (``birthday``, ``nationality``,
    ...) to their scraped values, and ``filmography`` maps category names
    (``Drama``, ``Movie``, ...) to lists of credit dicts. Both stay
    loosely typed because MDL's labels and credit fields vary by person.
    """

    id: str = ""
    people_id: Optional[str] = None
    slug: str = ""
    url: str = ""
    name: str = ""
    image: str = ""
    image_full: str = ""
    biography: str = ""
    nationality: Optional[str] = None
    birthday: str = ""
    age: Optional[int] = None
    personal_info: Dict[str, Any] = Field(default_factory=dict)
    filmography: Dict[str, Any] = Field(default_factory=dict)
    fetched_at: Optional[str] = None


class PersonPhotosResponse(_Envelope):
    """Photos from one person's gallery."""

    id: str = ""
    people_id: Optional[str] = None
    name: str = ""
    photos: List[PhotoItem] = Field(default_factory=list)


class SeasonalResponse(_Envelope):
    """Top titles for one year/quarter.

    ``year`` and ``quarter`` are integers here, matching the historical
    response for this endpoint (unlike the string ``year`` on items).
    """

    dramas: List[SeasonalItem] = Field(default_factory=list)
    year: int = 0
    quarter: int = 0
    season: str = ""


class DramaListResponse(_Envelope):
    """One user-created public list and the titles in it."""

    id: str = ""
    list_id: str = ""
    title: str = ""
    description: str = ""
    username: str = ""
    dramas: List[ListItem] = Field(default_factory=list)


class UserDramaListResponse(_Envelope):
    """One user's public watchlist."""

    username: str = ""
    user_id: str = ""
    dramas: List[WatchlistItem] = Field(default_factory=list)


class CalendarResponse(_Envelope):
    """Currently-airing titles grouped by weekday.

    ``days`` maps weekday names (``"Monday"`` ... ``"Sunday"``) to that
    day's titles; ``dates`` maps the same weekday names to the calendar
    date (ISO format) each one refers to in the current week.
    """

    days: Dict[str, List[CalendarItem]] = Field(default_factory=dict)
    dates: Dict[str, str] = Field(default_factory=dict)
    timezone: str = ""


class TopAiringResponse(_Envelope):
    """Top currently-airing titles."""

    dramas: List[TopAiringItem] = Field(default_factory=list)


class BirthdaysResponse(_Envelope):
    """People with a birthday on the requested date."""

    date: str = ""
    birthdays: List[BirthdayItem] = Field(default_factory=list)


class NewsResponse(_Envelope):
    """Latest news articles."""

    news: List[NewsItem] = Field(default_factory=list)


class HealthResponse(_Base):
    """Service health / version report."""

    status: str = "healthy"
    version: str = ""
    message: str = ""
    fetched_at: Optional[str] = None
