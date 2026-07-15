import sys
from pathlib import Path

# Ensure the plugin root is on sys.path so `channels.aic_art` is importable
sys.path.insert(0, str(Path(__file__).parent.parent))


def make_artwork(object_id: int = 1, title: str = "Test Artwork") -> dict:
    return {
        "object_id": object_id,
        "title": title,
        "artist": "Test Artist",
        "date": "1900",
        "medium": "Oil on canvas",
        "department": "Painting and Sculpture of Europe",
        "origin": "France",
        "primary_image": f"https://www.artic.edu/iiif/2/test-image-{object_id}/full/1686,/0/default.jpg",
        "small_image": f"https://www.artic.edu/iiif/2/test-image-{object_id}/full/400,/0/default.jpg",
        "object_url": f"https://www.artic.edu/artworks/{object_id}",
    }
