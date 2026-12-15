"""Small in-process TTL cache for scraped MyDramaList responses.

The cache exists to avoid re-scraping the same page on every request and
to keep serving the last good copy when MyDramaList is briefly
unreachable (stale-if-error).

Design points:

- **No stampede:** concurrent requests for the same key serialise on a
  per-key :class:`asyncio.Lock`. The first caller fetches; the rest wait
  and then read the fresh entry instead of each scraping upstream.
- **Mutation safety:** data is deep-copied both when stored and when
  returned, so neither the factory's caller nor a cache consumer can
  mutate the cached copy (or each other's copies).
- **Completion timestamps:** an entry's age is measured from when its
  fetch *finished*, not when it started, so slow scrapes do not eat into
  their own TTL.
- **Stale-if-error:** if a refresh fails and an expired entry exists, the
  stale copy is served (unless ``stale_if_error=False``). Cancellation is
  never converted into a stale response; it always propagates.

The cache is process-local and unbounded: keys are expected to be
endpoint + identifier strings, and entries are small JSON-shaped dicts.
It is not shared between workers or serverless instances.
"""

from __future__ import annotations

import asyncio
import copy
import os
import time
from typing import Any, Awaitable, Callable, Dict, Tuple

# An async callable that produces the value to cache. It must not call
# ``get_or_fetch`` for the same key (the per-key lock is not re-entrant
# and that would deadlock).
Factory = Callable[[], Awaitable[Any]]


def ttl_from_env(name: str, default: float) -> float:
    """Read a TTL (in seconds) from environment variable ``name``.

    Returns ``default`` when the variable is unset, empty, or not a valid
    number. A value of ``0`` or less is returned as-is: passing it to
    :meth:`TTLCache.get_or_fetch` disables caching for that key, which is
    a legitimate operator choice.
    """
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return float(default)
    try:
        return float(raw.strip())
    except ValueError:
        return float(default)


class TTLCache:
    """Async TTL cache with per-key locking and stale-if-error serving."""

    def __init__(self) -> None:
        # key -> (monotonic completion timestamp, deep-copied data)
        self._store: Dict[str, Tuple[float, Any]] = {}
        # key -> lock serialising fetches for that key
        self._locks: Dict[str, asyncio.Lock] = {}
        # key -> number of callers holding or waiting on the lock. Lets us
        # drop idle locks without racing a waiter that has been woken but
        # has not resumed yet (waiters hold a reference while queued).
        self._lock_refs: Dict[str, int] = {}
        self._hits = 0
        self._misses = 0

    async def get_or_fetch(
        self,
        key: str,
        ttl: float,
        factory: Factory,
        stale_if_error: bool = True,
    ) -> Tuple[Any, bool, float]:
        """Return ``(data, hit, age_seconds)`` for ``key``.

        If a fresh entry (younger than ``ttl`` seconds) exists it is
        returned with ``hit=True`` and its age. Otherwise ``factory`` is
        awaited exactly once for concurrent callers of the same key; its
        result is stored and returned with ``hit=False`` and age ``0.0``.

        If the factory raises and an expired entry exists, the stale copy
        is returned with ``hit=True`` and its true age, unless
        ``stale_if_error`` is false, in which case the exception
        propagates. With no entry at all the exception always propagates.

        A ``ttl`` of zero or less disables caching entirely for this call:
        the factory always runs, nothing is read or stored, and failures
        propagate (no stale copy is served).
        """
        if ttl <= 0:
            self._misses += 1
            data = await factory()
            return copy.deepcopy(data), False, 0.0

        lock = self._acquire_lock_ref(key)
        try:
            async with lock:
                entry = self._store.get(key)
                if entry is not None:
                    stored_at, stored_data = entry
                    age = time.monotonic() - stored_at
                    if age < ttl:
                        self._hits += 1
                        return copy.deepcopy(stored_data), True, age

                try:
                    data = await factory()
                except Exception:
                    if stale_if_error and entry is not None:
                        stored_at, stored_data = entry
                        self._hits += 1
                        return (
                            copy.deepcopy(stored_data),
                            True,
                            time.monotonic() - stored_at,
                        )
                    self._misses += 1
                    raise

                # Timestamp on completion, and copy twice: one copy for
                # the store, one for the caller, so neither the factory's
                # original object nor the caller's copy aliases the cache.
                stored_copy = copy.deepcopy(data)
                self._store[key] = (time.monotonic(), stored_copy)
                self._misses += 1
                return copy.deepcopy(stored_copy), False, 0.0
        finally:
            self._release_lock_ref(key)

    def clear(self) -> None:
        """Drop all cached entries and reset hit/miss counters.

        Fetches already in flight are unaffected and will repopulate
        their key when they complete.
        """
        self._store.clear()
        self._hits = 0
        self._misses = 0

    def stats(self) -> Dict[str, int]:
        """Return ``{"hits": ..., "misses": ..., "size": ...}``.

        A stale-if-error response counts as a hit (it was served from the
        cache); a failed fetch with nothing to serve counts as a miss.
        """
        return {
            "hits": self._hits,
            "misses": self._misses,
            "size": len(self._store),
        }

    # -- per-key lock bookkeeping -------------------------------------------
    # Both helpers are synchronous and contain no awaits, so under asyncio's
    # single-threaded scheduling each runs atomically with respect to other
    # coroutines. That is what makes the reference counting race-free.

    def _acquire_lock_ref(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        self._lock_refs[key] = self._lock_refs.get(key, 0) + 1
        return lock

    def _release_lock_ref(self, key: str) -> None:
        refs = self._lock_refs.get(key, 0) - 1
        if refs <= 0:
            self._lock_refs.pop(key, None)
            lock = self._locks.get(key)
            if lock is not None and not lock.locked():
                del self._locks[key]
        else:
            self._lock_refs[key] = refs
