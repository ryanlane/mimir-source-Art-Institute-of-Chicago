"""Tests for aic-art channel models."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from channels.aic_art.models import ArtworkCache, Settings

_ARTWORKS = [{"object_id": 1, "title": "The Bedroom", "artist": "Vincent van Gogh", "primary_image": "http://example.com/img.jpg"}]


class TestSettings:
    def test_defaults(self):
        s = Settings()
        assert len(s.galleries) == 3
        assert s.fit_mode == "letterbox"

    def test_to_dict_roundtrip(self):
        s = Settings()
        s2 = Settings.from_dict(s.to_dict())
        assert s2.fit_mode == s.fit_mode
        assert len(s2.galleries) == len(s.galleries)

    def test_from_dict_ignores_unknown(self):
        s = Settings.from_dict({"fit_mode": "fill", "nonexistent": 99})
        assert s.fit_mode == "fill"

    def test_no_secret_fields_to_mask(self):
        s = Settings()
        pub = s.to_public_dict()
        assert pub == s.to_dict()

    def test_overlay_defaults(self):
        s = Settings()
        assert s.overlay_enabled is False
        assert s.overlay_position == "bottom_left"
        assert s.overlay_fields == ["title", "artist"]
        assert s.include_metadata_in_response is False

    def test_invalid_overlay_position_falls_back(self):
        s = Settings(overlay_position="diagonally-off-screen")
        assert s.overlay_position == "bottom_left"

    def test_invalid_overlay_fields_are_filtered(self):
        s = Settings(overlay_fields=["title", "not_a_real_field", "medium"])
        assert s.overlay_fields == ["title", "medium"]

    def test_empty_overlay_fields_falls_back_to_default(self):
        s = Settings(overlay_fields=["not_a_real_field"])
        assert s.overlay_fields == ["title", "artist"]

    def test_overlay_settings_roundtrip(self):
        s = Settings(overlay_enabled=True, overlay_position="top_right", overlay_fields=["date", "medium"])
        s2 = Settings.from_dict(s.to_dict())
        assert s2.overlay_enabled is True
        assert s2.overlay_position == "top_right"
        assert s2.overlay_fields == ["date", "medium"]

    def test_origin_field_is_a_valid_overlay_field(self):
        s = Settings(overlay_fields=["origin", "not_real"])
        assert s.overlay_fields == ["origin"]

    def test_overlay_font_defaults(self):
        s = Settings()
        assert s.overlay_font_scale == "medium"
        assert s.overlay_font_family == "sans"

    def test_invalid_overlay_font_scale_falls_back(self):
        s = Settings(overlay_font_scale="gigantic")
        assert s.overlay_font_scale == "medium"

    def test_invalid_overlay_font_family_falls_back(self):
        s = Settings(overlay_font_family="comic-sans")
        assert s.overlay_font_family == "sans"

    def test_valid_overlay_font_scale_and_family_accepted(self):
        s = Settings(overlay_font_scale="x_large", overlay_font_family="mono")
        assert s.overlay_font_scale == "x_large"
        assert s.overlay_font_family == "mono"

    def test_overlay_font_settings_roundtrip(self):
        s = Settings(overlay_font_scale="large", overlay_font_family="serif")
        s2 = Settings.from_dict(s.to_dict())
        assert s2.overlay_font_scale == "large"
        assert s2.overlay_font_family == "serif"

    def test_default_department_gallery_uses_string_id(self):
        """AIC department IDs are strings like 'PC-4', unlike Met's integer IDs."""
        s = Settings()
        dept_gallery = next(g for g in s.galleries if g["type"] == "department")
        assert isinstance(dept_gallery["department_id"], str)
        assert dept_gallery["department_id"].startswith("PC-")


class TestArtworkCache:
    @pytest.fixture
    def cache(self, tmp_path):
        return ArtworkCache(tmp_path / "artworks.json")

    def test_empty_state_has_galleries_key(self, cache):
        assert "galleries" in cache._data

    def test_needs_refresh_when_missing(self, cache):
        assert cache.needs_refresh("highlights", 168) is True

    def test_update_then_no_refresh(self, cache):
        cache.update("highlights", _ARTWORKS)
        assert cache.needs_refresh("highlights", 168) is False

    def test_get_artworks(self, cache):
        cache.update("highlights", _ARTWORKS)
        arts = cache.get_artworks("highlights")
        assert arts[0]["title"] == "The Bedroom"

    def test_get_artworks_combined(self, cache):
        cache.update("highlights", _ARTWORKS)
        cache.update("impressionism", [{"object_id": 2, "title": "The Bedroom"}])
        combined = cache.get_artworks_combined()
        assert len(combined) == 2

    def test_remove_gallery(self, cache):
        cache.update("highlights", _ARTWORKS)
        cache.remove_gallery("highlights")
        assert cache.get_artworks("highlights") == []

    def test_mark_stale(self, cache):
        cache.update("highlights", _ARTWORKS)
        cache.mark_stale("highlights")
        assert cache.needs_refresh("highlights", 1) is True

    def test_stats(self, cache):
        cache.update("highlights", _ARTWORKS)
        assert cache.stats()["highlights"]["count"] == 1

    def test_persists_to_disk(self, tmp_path):
        c1 = ArtworkCache(tmp_path / "a.json")
        c1.update("highlights", _ARTWORKS)
        c2 = ArtworkCache(tmp_path / "a.json")
        assert c2.get_artworks("highlights")[0]["title"] == "The Bedroom"

    def test_corrupt_file_starts_with_empty_state(self, tmp_path):
        p = tmp_path / "a.json"
        p.write_text("{{bad}}")
        c = ArtworkCache(p)
        assert c._data == {"galleries": {}}
