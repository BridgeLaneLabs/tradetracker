"""Every link and image on our own pages points at something that exists.

Catches the classic broken page: an image renamed, a page moved, a typo in a path.
Only checks our own files (links starting with / or a relative path); links to
other websites are left alone so the tests never depend on the internet.
"""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

SITE = Path(__file__).resolve().parent.parent / "site"
PAGES = sorted(SITE.rglob("*.html"))
ATTR = re.compile(
    r'''(?:href|src)\s*=\s*["']([^"']+)["']'''      # <a href>, <img src>, <script src>
    r'''|url\(\s*["']?([^"')]+)["']?\s*\)''',         # CSS background images
    re.IGNORECASE,
)
SKIP = ("http://", "https://", "//", "mailto:", "tel:", "data:", "javascript:", "#", "{{")

# Paths the app answers itself (not files in site/).
APP_ROUTES = {"/health"}


def local_links(page: Path):
    for groups in ATTR.findall(page.read_text(encoding="utf-8")):
        raw = next(g for g in groups if g).strip()
        if raw.startswith(SKIP):
            continue
        path = unquote(urlsplit(raw).path)
        if path:
            yield raw, path


def resolves(page: Path, path: str) -> bool:
    if path in APP_ROUTES or path.startswith("/api/"):
        return True
    target = (SITE / path.lstrip("/")) if path.startswith("/") else (page.parent / path)
    target = target.resolve()
    if target.is_dir():
        target = target / "index.html"
    return target.is_file() and SITE.resolve() in target.parents


def test_site_has_pages():
    assert PAGES, "no .html files found in site/"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(SITE)))
def test_local_links_exist(page):
    broken = [raw for raw, path in local_links(page) if not resolves(page, path)]
    assert not broken, f"{page.relative_to(SITE)} links to missing files: {broken}"
