"""Find one skill page by name, also after it got another number."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path


def find_page(name: str, pages: Iterable[Path]) -> Path | None:
    """Return the page called ``name``, else the only page with that topic.

    The topic is the name without its number, so ``01_config-v3`` still finds
    ``60_config-v3``. A topic that several pages share finds nothing.
    """
    pages = list(pages)
    exact = next((page for page in pages if page.stem == name), None)
    if exact is not None:
        return exact
    number, _, topic = name.partition("_")
    if not number.isdigit() or not topic:
        return None
    same = [
        page
        for page in pages
        if page.stem.partition("_")[0].isdigit()
        and page.stem.partition("_")[2] == topic
    ]
    return same[0] if len(same) == 1 else None
