import json
from pathlib import Path

from billing_service.main import app

FILE = Path(__file__).parents[2] / "docs" / "openapi.json"


def test_published_openapi_matches_the_api() -> None:
    """Se falhar: `uv run poe openapi`."""
    assert json.loads(FILE.read_text(encoding="utf-8")) == app.openapi()
