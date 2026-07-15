"""Art Institute of Chicago API HTTP helpers.

All network I/O is synchronous (requests library); callers wrap with
asyncio.to_thread so the FastAPI event loop is never blocked.

API docs: https://api.artic.edu/docs/
Rate limit: 60 requests/minute per IP for anonymous callers.

Unlike the Met Collection API, AIC's /artworks/search endpoint returns full
artwork records (title, artist, image_id, etc.) directly in the search
response when a `fields` list is supplied — there's no need for a second
per-object "detail" fetch like the Met plugin's fetcher does. This makes
building a gallery's artwork list a handful of paginated search calls
instead of one-list-call-plus-N-detail-calls.
"""
from __future__ import annotations

import json
import logging
import math
import random
import time
from typing import Any, Dict, List, Optional

import requests

from .mimir_utils import http_session

logger = logging.getLogger("mimir.channels.aicart.fetcher")

_API_BASE = "https://api.artic.edu/api/v1"
_DEFAULT_IIIF_BASE = "https://www.artic.edu/iiif/2"
_USER_AGENT = "MimirAICArt/1.0 (https://github.com/ryanlane/mimir-source-Art-Institute-of-Chicago)"
# AIC asks anonymous callers to identify themselves via this header (project
# name + contact) in addition to a normal User-Agent — see API docs above.
_AIC_USER_AGENT = "mimir-source-aic-art (https://github.com/ryanlane/mimir-source-Art-Institute-of-Chicago)"
_HEADERS = {"User-Agent": _USER_AGENT, "AIC-User-Agent": _AIC_USER_AGENT}

_SEARCH_PAGE_SIZE = 100          # AIC's documented max `limit` per page
_SEARCH_OFFSET_CAP = 10_000      # search can't page past this (ES deep-paging limit)
_PRIMARY_WIDTH = 1686            # matches the "large" preset artic.edu's own viewer uses
_SMALL_WIDTH = 400

_ARTWORK_FIELDS = (
    "id,title,artist_display,date_display,date_start,date_end,"
    "medium_display,department_title,place_of_origin,image_id,is_public_domain"
)


def _session() -> requests.Session:
    s = http_session(_USER_AGENT)
    s.headers["AIC-User-Agent"] = _AIC_USER_AGENT
    return s


def _image_url(iiif_base: str, image_id: str, width: int) -> str:
    return f"{iiif_base}/{image_id}/full/{width},/0/default.jpg"


def _clean_artist(raw: str) -> str:
    """AIC's artist_display mixes newline- and paren-style nationality/dates
    (e.g. "George Inness\\nAmerican, 1825-1894"); flatten to one line."""
    if not raw:
        return ""
    return ", ".join(part.strip() for part in raw.split("\n") if part.strip())


def fetch_departments() -> List[Dict[str, Any]]:
    """Return [{departmentId, displayName}, ...] from the AIC API.

    Normalized to the same shape as the Met plugin's fetch_departments() so
    the manager UI's department dropdown logic can stay identical.
    """
    try:
        resp = requests.get(
            f"{_API_BASE}/departments",
            params={"limit": 50, "fields": "id,title"},
            headers=_HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        depts = resp.json().get("data", [])
        return [
            {"departmentId": d["id"], "displayName": d["title"]}
            for d in depts
            if d.get("id") and d.get("title")
        ]
    except Exception as exc:
        logger.warning("[AICArt] Department list fetch failed: %s", exc)
        return []


def _build_filters(gallery: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Translate a gallery config dict into an Elasticsearch bool `filter` list."""
    filters: List[Dict[str, Any]] = [{"exists": {"field": "image_id"}}]
    if gallery.get("is_public_domain", True):
        filters.append({"term": {"is_public_domain": True}})
    if gallery.get("type") == "highlights":
        filters.append({"term": {"is_boosted": True}})
    if gallery.get("department_id"):
        filters.append({"term": {"department_id": str(gallery["department_id"])}})
    if gallery.get("date_begin"):
        filters.append({"range": {"date_start": {"gte": int(gallery["date_begin"])}}})
    if gallery.get("date_end"):
        filters.append({"range": {"date_end": {"lte": int(gallery["date_end"])}}})
    if gallery.get("medium", "").strip():
        filters.append({"match": {"medium_display": gallery["medium"].strip()}})
    return filters


def _search_page(
    gallery: Dict[str, Any],
    page: int,
    limit: int,
    sess: Optional[requests.Session] = None,
) -> Dict[str, Any]:
    """Fetch one page of /artworks/search results for a gallery config.

    Returns the raw parsed JSON body (or {} on failure) so callers can read
    both `data` and `pagination`.
    """
    q = (gallery.get("q") or "").strip()
    payload: Dict[str, Any] = {
        "query": {"bool": {"filter": _build_filters(gallery)}},
        "fields": _ARTWORK_FIELDS,
        "limit": limit,
        "page": page,
    }
    if gallery.get("type") == "search" and q:
        payload["q"] = q

    try:
        requester = sess or requests
        resp = requester.get(
            f"{_API_BASE}/artworks/search",
            params={"params": json.dumps(payload)},
            headers=_HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        logger.warning("[AICArt] Search page fetch failed for '%s' page %d: %s", gallery.get("id"), page, exc)
        return {}


def fetch_count(gallery: Dict[str, Any]) -> int:
    """Return the total number of matching artworks for a gallery config (for the UI's count-estimate)."""
    body = _search_page(gallery, page=1, limit=1)
    return body.get("pagination", {}).get("total", 0)


def _artwork_from_item(item: Dict[str, Any], iiif_base: str) -> Optional[Dict[str, Any]]:
    image_id = item.get("image_id")
    if not image_id:
        return None
    return {
        "object_id": item["id"],
        "title": item.get("title") or "",
        "artist": _clean_artist(item.get("artist_display") or ""),
        "date": item.get("date_display") or "",
        "medium": item.get("medium_display") or "",
        "department": item.get("department_title") or "",
        "origin": item.get("place_of_origin") or "",
        "primary_image": _image_url(iiif_base, image_id, _PRIMARY_WIDTH),
        "small_image": _image_url(iiif_base, image_id, _SMALL_WIDTH),
        "object_url": f"https://www.artic.edu/artworks/{item['id']}",
    }


def fetch_gallery_artworks(
    gallery: Dict[str, Any],
    max_count: int = 200,
) -> List[Dict[str, Any]]:
    """
    Build a pre-cached artwork list for a gallery.

    Strategy:
      1. Look up the total match count (single small API call).
      2. Search-type galleries keep the API's relevance ranking, so pages are
         fetched in order starting at page 1 (most representative items first).
      3. Highlights/department galleries pick a random starting page (bounded
         by AIC's 10,000-result deep-paging cap) so repeated refreshes surface
         different artworks across the pool.
      4. Page forward (wrapping back to page 1) until max_count artworks are
         collected or the navigable pool is exhausted.
    """
    sess = _session()
    limit = min(_SEARCH_PAGE_SIZE, max_count) or _SEARCH_PAGE_SIZE

    first = _search_page(gallery, page=1, limit=1, sess=sess)
    total = first.get("pagination", {}).get("total", 0)
    if not total:
        return []

    navigable_total = min(total, _SEARCH_OFFSET_CAP)
    total_pages = max(1, math.ceil(navigable_total / limit))

    gtype = gallery.get("type", "highlights")
    if gtype == "search":
        start_page = 1
    else:
        start_page = random.randint(1, total_pages)

    artworks: List[Dict[str, Any]] = []
    iiif_base = _DEFAULT_IIIF_BASE
    seen_pages = 0

    while len(artworks) < max_count and seen_pages < total_pages:
        page = ((start_page - 1 + seen_pages) % total_pages) + 1
        seen_pages += 1
        body = _search_page(gallery, page=page, limit=limit, sess=sess)
        if not body:
            continue
        iiif_base = body.get("config", {}).get("iiif_url", iiif_base) or iiif_base
        for item in body.get("data", []):
            artwork = _artwork_from_item(item, iiif_base)
            if artwork:
                artworks.append(artwork)
            if len(artworks) >= max_count:
                break
        time.sleep(0.05)  # be polite between page fetches — well within the 60/min anonymous limit

    logger.info(
        "[AICArt] Gallery '%s': %d artworks from %d page(s) (pool of %d)",
        gallery.get("id"), len(artworks), seen_pages, total,
    )
    return artworks


def fetch_artwork_image(image_url: str) -> Optional[bytes]:
    """Fetch image bytes from an artic.edu IIIF image URL."""
    if not image_url:
        return None
    try:
        resp = requests.get(
            image_url,
            headers={"User-Agent": _USER_AGENT},
            timeout=30,
        )
        if resp.status_code != 200:
            return None
        ct = resp.headers.get("content-type", "")
        if not any(t in ct for t in ("image/jpeg", "image/png", "image/webp")):
            return None
        if len(resp.content) < 1000:
            return None
        return resp.content
    except Exception as exc:
        logger.warning("[AICArt] Image fetch failed url=%s…: %s", image_url[:80], exc)
        return None
