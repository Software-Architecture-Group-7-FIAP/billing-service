"""Grava docs/openapi.json a partir da aplicacao: `uv run poe openapi`."""

import json
from pathlib import Path

from billing_service.main import app

FILE = Path(__file__).parents[1] / "docs" / "openapi.json"

FILE.write_text(
    json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
)
