"""Latest released version of a package, asked from the PyPI JSON API.

An answer is a :class:`Release` or a :class:`NoAnswer` that says why there is
none. There is no third outcome, so a caller cannot take silence for "current".
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterable

PYPI_URL = "https://pypi.org/pypi"
TIMEOUT_S = 10.0
PARALLEL_REQUESTS = 6


@dataclass(frozen=True)
class Release:
    """The newest release of one package; ``released`` is its date or ``""``."""

    version: str
    released: str = ""


@dataclass(frozen=True)
class NoAnswer:
    """PyPI gave no usable answer for one package."""

    reason: str


def fetch_latest(
    name: str, *, base_url: str = PYPI_URL, timeout_s: float = TIMEOUT_S
) -> Release:
    """Ask PyPI for one package. Raises when there is no usable answer."""
    url = f"{base_url}/{urllib.parse.quote(name, safe='')}/json"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "sac-image-check"}
    )
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        payload = json.load(response)
    uploads = [
        str(row["upload_time_iso_8601"])
        for row in payload.get("urls") or []
        if row.get("upload_time_iso_8601")
    ]
    return Release(
        version=str(payload["info"]["version"]),
        released=min(uploads)[:10] if uploads else "",
    )


def ask_latest(
    names: Iterable[str],
    *,
    fetch: Callable[[str], Release] = fetch_latest,
    parallel: int = PARALLEL_REQUESTS,
) -> dict[str, Release | NoAnswer]:
    """Ask for every distinct name once, a few at a time."""

    def ask(name: str) -> Release | NoAnswer:
        try:
            return fetch(name)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return NoAnswer("not on PyPI")
            return NoAnswer(f"PyPI answered HTTP {exc.code}")
        except Exception as exc:  # stx-allow: fallback (reason: one failed question must not end the check; it is returned as NoAnswer, printed as "unknown" with this reason on stdout by `sac image list-outdated`, and gives exit status 3)
            return NoAnswer(f"PyPI could not be asked: {exc or type(exc).__name__}")

    distinct = sorted(set(names))
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        return dict(zip(distinct, pool.map(ask, distinct)))


__all__ = ["NoAnswer", "PYPI_URL", "Release", "ask_latest", "fetch_latest"]
