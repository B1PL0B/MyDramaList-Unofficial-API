"""Error type shared by the MyDramaList scraper API.

Every failure that reaches a client is expressed as a :class:`ScraperError`
carrying an HTTP ``status_code``, a stable machine-readable ``error_type``,
a user-facing ``suggested_action`` and an optional user-safe ``detail``.

Nothing in this module may leak upstream response bodies, stack traces, or
other internals: messages here are written for API consumers.
"""

from __future__ import annotations

from typing import Any, Dict


class ScraperError(Exception):
    """An error that can be returned to an API client as-is.

    Attributes:
        status_code: HTTP status code for the response.
        error_type: Stable machine-readable category, e.g. ``"not_found"``,
            ``"rate_limited"``, ``"invalid_parameter"``.
        suggested_action: Short user-facing guidance on what to do next.
        detail: Optional user-safe explanation. Never put upstream HTML,
            exception text, or other internals here.
    """

    def __init__(
        self,
        status_code: int,
        error_type: str,
        suggested_action: str,
        detail: str = "",
    ) -> None:
        self.status_code = status_code
        self.error_type = error_type
        self.suggested_action = suggested_action
        self.detail = detail
        super().__init__(detail or suggested_action or error_type)

    def to_dict(self) -> Dict[str, Any]:
        """Return the JSON-serialisable error envelope for this error."""
        return {
            "code": self.status_code,
            "error": True,
            "error_type": self.error_type,
            "description": self.detail or self.suggested_action,
            "suggested_action": self.suggested_action,
        }

    def __repr__(self) -> str:
        return (
            f"ScraperError(status_code={self.status_code!r}, "
            f"error_type={self.error_type!r}, "
            f"suggested_action={self.suggested_action!r}, "
            f"detail={self.detail!r})"
        )


def upstream_error(status_code: int, detail: str = "") -> ScraperError:
    """Map an upstream (MyDramaList) HTTP status to a client-safe error.

    Mapping:
        - ``404`` -> ``404 not_found`` (the resource genuinely does not exist)
        - ``429`` -> ``429 rate_limited`` (client should back off)
        - ``403`` -> ``502 upstream_blocked`` (upstream refused the scraper;
          not the client's fault, so not forwarded as a 403)
        - ``5xx`` -> ``502 upstream_error``
        - any other ``4xx`` (including 400/401) -> ``502 upstream_error``
        - anything else (redirects, success codes, unparseable values)
          -> ``502 upstream_error``

    Args:
        status_code: The HTTP status returned by the upstream request.
        detail: Optional user-safe detail override. Callers must never pass
            upstream response text here; when omitted, a generic message
            for the mapped category is used.
    """
    try:
        code = int(status_code)
    except (TypeError, ValueError):
        code = 0

    if code == 404:
        return ScraperError(
            404,
            "not_found",
            "Check the identifier or slug and try again.",
            detail or "The requested resource was not found on MyDramaList.",
        )
    if code == 429:
        return ScraperError(
            429,
            "rate_limited",
            "Wait a few minutes before retrying.",
            detail or "MyDramaList is rate-limiting requests.",
        )
    if code == 403:
        return ScraperError(
            502,
            "upstream_blocked",
            "Try again later.",
            detail or "MyDramaList refused the upstream request.",
        )
    # 5xx, every other 4xx, and anything unexpected are all upstream faults
    # from the client's point of view.
    return ScraperError(
        502,
        "upstream_error",
        "Try again later.",
        detail or "MyDramaList returned an unexpected response.",
    )
