"""Tests for fetcher.py — all HTTP calls are mocked via unittest.mock."""
import json
from unittest.mock import MagicMock, patch

import pytest

from channels.aic_art import fetcher


def _mock_response(status_code=200, json_data=None, content=b"", content_type="image/jpeg"):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.content = content
    resp.headers = {"content-type": content_type}
    resp.raise_for_status = MagicMock()
    return resp


# ---------------------------------------------------------------------------
# fetch_departments
# ---------------------------------------------------------------------------

class TestFetchDepartments:
    def test_returns_normalized_department_list(self):
        data = {"data": [
            {"id": "PC-4", "title": "Arts of Greece, Rome, and Byzantium"},
            {"id": "PC-10", "title": "Painting and Sculpture of Europe"},
        ]}
        with patch("channels.aic_art.fetcher.requests.get", return_value=_mock_response(json_data=data)):
            result = fetcher.fetch_departments()
        assert len(result) == 2
        assert result[0]["departmentId"] == "PC-4"
        assert result[0]["displayName"] == "Arts of Greece, Rome, and Byzantium"
        assert result[1]["departmentId"] == "PC-10"

    def test_skips_entries_missing_id_or_title(self):
        data = {"data": [{"id": "PC-1", "title": ""}, {"id": "", "title": "Untitled Dept"}]}
        with patch("channels.aic_art.fetcher.requests.get", return_value=_mock_response(json_data=data)):
            result = fetcher.fetch_departments()
        assert result == []

    def test_returns_empty_list_on_network_error(self):
        with patch("channels.aic_art.fetcher.requests.get", side_effect=Exception("timeout")):
            result = fetcher.fetch_departments()
        assert result == []

    def test_returns_empty_list_on_http_error(self):
        resp = _mock_response(status_code=503)
        resp.raise_for_status.side_effect = Exception("503 Service Unavailable")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_departments()
        assert result == []


# ---------------------------------------------------------------------------
# _build_filters
# ---------------------------------------------------------------------------

class TestBuildFilters:
    def test_always_requires_image_id(self):
        filters = fetcher._build_filters({"type": "highlights"})
        assert {"exists": {"field": "image_id"}} in filters

    def test_highlights_type_adds_is_boosted(self):
        filters = fetcher._build_filters({"type": "highlights", "is_public_domain": True})
        assert {"term": {"is_boosted": True}} in filters

    def test_non_highlights_type_omits_is_boosted(self):
        filters = fetcher._build_filters({"type": "department", "department_id": "PC-10"})
        assert {"term": {"is_boosted": True}} not in filters

    def test_public_domain_flag(self):
        filters = fetcher._build_filters({"type": "highlights", "is_public_domain": True})
        assert {"term": {"is_public_domain": True}} in filters

    def test_public_domain_omitted_when_false(self):
        filters = fetcher._build_filters({"type": "highlights", "is_public_domain": False})
        assert {"term": {"is_public_domain": True}} not in filters

    def test_department_id_included_as_string_term(self):
        filters = fetcher._build_filters({"type": "department", "department_id": "PC-10"})
        assert {"term": {"department_id": "PC-10"}} in filters

    def test_date_range_included(self):
        filters = fetcher._build_filters({
            "type": "highlights",
            "date_begin": 1800,
            "date_end": 1900,
        })
        assert {"range": {"date_start": {"gte": 1800}}} in filters
        assert {"range": {"date_end": {"lte": 1900}}} in filters

    def test_medium_included_when_set(self):
        filters = fetcher._build_filters({"type": "department", "department_id": "PC-9", "medium": "Oil on canvas"})
        assert {"match": {"medium_display": "Oil on canvas"}} in filters

    def test_medium_excluded_when_empty(self):
        filters = fetcher._build_filters({"type": "highlights", "medium": ""})
        assert not any("medium_display" in f.get("match", {}) for f in filters)

    def test_medium_excluded_when_whitespace_only(self):
        filters = fetcher._build_filters({"type": "highlights", "medium": "   "})
        assert not any("medium_display" in f.get("match", {}) for f in filters)


# ---------------------------------------------------------------------------
# _search_page / fetch_count
# ---------------------------------------------------------------------------

class TestSearchPage:
    def test_hits_search_endpoint_with_json_params(self):
        gallery = {"id": "test", "type": "highlights", "is_public_domain": True}
        resp = _mock_response(json_data={"data": [], "pagination": {"total": 0}})
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp) as mock_get:
            fetcher._search_page(gallery, page=1, limit=100)
        url = mock_get.call_args[0][0]
        assert url.endswith("/artworks/search")
        payload = json.loads(mock_get.call_args[1]["params"]["params"])
        assert payload["page"] == 1
        assert payload["limit"] == 100
        assert "q" not in payload

    def test_search_type_includes_q(self):
        gallery = {"id": "test", "type": "search", "q": "impressionism", "is_public_domain": True}
        resp = _mock_response(json_data={"data": [], "pagination": {"total": 0}})
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp) as mock_get:
            fetcher._search_page(gallery, page=1, limit=100)
        payload = json.loads(mock_get.call_args[1]["params"]["params"])
        assert payload["q"] == "impressionism"

    def test_returns_empty_dict_on_network_error(self):
        gallery = {"id": "test", "type": "highlights"}
        with patch("channels.aic_art.fetcher.requests.get", side_effect=Exception("network error")):
            result = fetcher._search_page(gallery, page=1, limit=100)
        assert result == {}


class TestFetchCount:
    def test_returns_pagination_total(self):
        gallery = {"id": "test", "type": "highlights"}
        resp = _mock_response(json_data={"data": [], "pagination": {"total": 425}})
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            count = fetcher.fetch_count(gallery)
        assert count == 425

    def test_returns_zero_when_request_fails(self):
        gallery = {"id": "test", "type": "highlights"}
        with patch("channels.aic_art.fetcher.requests.get", side_effect=Exception("timeout")):
            count = fetcher.fetch_count(gallery)
        assert count == 0


# ---------------------------------------------------------------------------
# _artwork_from_item
# ---------------------------------------------------------------------------

class TestArtworkFromItem:
    def _item(self, **overrides):
        item = {
            "id": 28560,
            "title": "The Bedroom",
            "artist_display": "Vincent van Gogh\nDutch, 1853-1890",
            "date_display": "1889",
            "medium_display": "Oil on canvas",
            "department_title": "Painting and Sculpture of Europe",
            "place_of_origin": "France",
            "image_id": "6644829f-f292-c5c4-a73c-0356a6fdbf0d",
        }
        item.update(overrides)
        return item

    def test_maps_all_fields(self):
        artwork = fetcher._artwork_from_item(self._item(), "https://www.artic.edu/iiif/2")
        assert artwork["object_id"] == 28560
        assert artwork["title"] == "The Bedroom"
        assert artwork["artist"] == "Vincent van Gogh, Dutch, 1853-1890"
        assert artwork["date"] == "1889"
        assert artwork["medium"] == "Oil on canvas"
        assert artwork["department"] == "Painting and Sculpture of Europe"
        assert artwork["origin"] == "France"
        assert artwork["object_url"] == "https://www.artic.edu/artworks/28560"

    def test_builds_iiif_image_urls_from_image_id(self):
        artwork = fetcher._artwork_from_item(self._item(), "https://www.artic.edu/iiif/2")
        assert artwork["primary_image"] == (
            "https://www.artic.edu/iiif/2/6644829f-f292-c5c4-a73c-0356a6fdbf0d/full/1686,/0/default.jpg"
        )
        assert artwork["small_image"] == (
            "https://www.artic.edu/iiif/2/6644829f-f292-c5c4-a73c-0356a6fdbf0d/full/400,/0/default.jpg"
        )

    def test_returns_none_when_no_image_id(self):
        item = self._item(image_id=None)
        assert fetcher._artwork_from_item(item, "https://www.artic.edu/iiif/2") is None

    def test_flattens_newline_artist_display(self):
        artwork = fetcher._artwork_from_item(self._item(artist_display="Judy Fiskin\nAmerican, born 1945"), "x")
        assert artwork["artist"] == "Judy Fiskin, American, born 1945"

    def test_missing_optional_fields_become_empty_strings(self):
        item = self._item()
        del item["date_display"]
        del item["place_of_origin"]
        artwork = fetcher._artwork_from_item(item, "x")
        assert artwork["date"] == ""
        assert artwork["origin"] == ""


# ---------------------------------------------------------------------------
# fetch_gallery_artworks
# ---------------------------------------------------------------------------

class TestFetchGalleryArtworks:
    def _page_body(self, ids, total=None, iiif_base="https://www.artic.edu/iiif/2"):
        return {
            "pagination": {"total": total if total is not None else len(ids)},
            "data": [
                {
                    "id": oid,
                    "title": f"Artwork {oid}",
                    "artist_display": "Test Artist",
                    "date_display": "1900",
                    "medium_display": "Oil",
                    "department_title": "Paintings",
                    "place_of_origin": "",
                    "image_id": f"img-{oid}",
                }
                for oid in ids
            ],
            "config": {"iiif_url": iiif_base},
        }

    def test_returns_up_to_max_count_artworks(self):
        gallery = {"id": "test", "type": "highlights", "is_public_domain": True}
        page = self._page_body(list(range(1, 101)), total=100)
        with patch.object(fetcher, "_search_page", return_value=page), patch("time.sleep"):
            artworks = fetcher.fetch_gallery_artworks(gallery, max_count=10)
        assert len(artworks) == 10

    def test_returns_empty_list_when_total_is_zero(self):
        gallery = {"id": "test", "type": "search", "q": "noresults", "is_public_domain": True}
        empty = {"pagination": {"total": 0}, "data": []}
        with patch.object(fetcher, "_search_page", return_value=empty):
            artworks = fetcher.fetch_gallery_artworks(gallery)
        assert artworks == []

    def test_skips_items_without_image_id(self):
        gallery = {"id": "test", "type": "department", "department_id": "PC-10", "is_public_domain": True}
        page = self._page_body([1, 2, 3, 4, 5], total=5)
        for item in page["data"]:
            if item["id"] % 2 == 0:
                item["image_id"] = None
        with patch.object(fetcher, "_search_page", return_value=page), patch("time.sleep"):
            artworks = fetcher.fetch_gallery_artworks(gallery, max_count=10)
        assert len(artworks) == 3
        assert all(a["object_id"] % 2 == 1 for a in artworks)

    def test_search_gallery_starts_at_page_one(self):
        """Search results should use API relevance order, so paging must start at page 1."""
        gallery = {"id": "test", "type": "search", "q": "monet", "is_public_domain": True}
        first_page = self._page_body(list(range(1, 51)), total=200)
        requested_pages = []

        def track_page(gallery, page, limit, sess=None):
            requested_pages.append(page)
            return first_page

        with patch.object(fetcher, "_search_page", side_effect=track_page), patch("time.sleep"):
            fetcher.fetch_gallery_artworks(gallery, max_count=5)

        assert requested_pages[0] == 1  # the count-lookup call
        assert requested_pages[1] == 1  # the first real fetch page, in relevance order

    def test_highlights_gallery_can_start_on_a_random_page(self):
        gallery = {"id": "test", "type": "highlights", "is_public_domain": True}
        # 500 total / 100 per page = 5 pages navigable
        with patch("random.randint", return_value=3) as mock_randint:
            page = self._page_body(list(range(1, 101)), total=500)
            with patch.object(fetcher, "_search_page", return_value=page), patch("time.sleep"):
                fetcher.fetch_gallery_artworks(gallery, max_count=10)
        mock_randint.assert_called_once()

    def test_uses_iiif_base_from_response_config(self):
        gallery = {"id": "test", "type": "highlights", "is_public_domain": True}
        page = self._page_body([1], total=1, iiif_base="https://custom.iiif.example/2")
        with patch.object(fetcher, "_search_page", return_value=page), patch("time.sleep"):
            artworks = fetcher.fetch_gallery_artworks(gallery, max_count=5)
        assert artworks[0]["primary_image"].startswith("https://custom.iiif.example/2/")


# ---------------------------------------------------------------------------
# fetch_artwork_image
# ---------------------------------------------------------------------------

class TestFetchArtworkImage:
    def test_returns_bytes_for_valid_jpeg(self):
        img_bytes = b"\xff\xd8\xff" + b"X" * 1200
        resp = _mock_response(status_code=200, content=img_bytes, content_type="image/jpeg")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_artwork_image("https://example.com/img.jpg")
        assert result == img_bytes

    def test_returns_bytes_for_valid_png(self):
        img_bytes = b"\x89PNG" + b"X" * 1200
        resp = _mock_response(status_code=200, content=img_bytes, content_type="image/png")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_artwork_image("https://example.com/img.png")
        assert result == img_bytes

    def test_returns_none_for_non_200_status(self):
        resp = _mock_response(status_code=404, content=b"not found", content_type="image/jpeg")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_artwork_image("https://example.com/img.jpg")
        assert result is None

    def test_returns_none_for_wrong_content_type(self):
        resp = _mock_response(status_code=200, content=b"x" * 2000, content_type="text/html")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_artwork_image("https://example.com/page.html")
        assert result is None

    def test_returns_none_when_content_under_1kb(self):
        resp = _mock_response(status_code=200, content=b"tiny", content_type="image/jpeg")
        with patch("channels.aic_art.fetcher.requests.get", return_value=resp):
            result = fetcher.fetch_artwork_image("https://example.com/img.jpg")
        assert result is None

    def test_returns_none_for_empty_url(self):
        result = fetcher.fetch_artwork_image("")
        assert result is None

    def test_returns_none_on_network_error(self):
        with patch("channels.aic_art.fetcher.requests.get", side_effect=Exception("connection refused")):
            result = fetcher.fetch_artwork_image("https://example.com/img.jpg")
        assert result is None
