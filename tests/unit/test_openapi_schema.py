"""Keep the committed web OpenAPI snapshot in sync with the FastAPI app."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from wealthtracker.main import app

SNAPSHOT = Path(__file__).resolve().parents[2] / "apps" / "web" / "openapi.json"
REGENERATE = "npm --prefix apps/web run generate:api"


def _render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def test_openapi_snapshot_matches_fastapi_app() -> None:
    assert SNAPSHOT.is_file(), f"Missing {SNAPSHOT}; run: {REGENERATE}"
    committed = SNAPSHOT.read_text(encoding="utf-8")
    current = _render(app.openapi())
    assert committed == current, (
        f"{SNAPSHOT} is out of date with FastAPI app.openapi(); run: {REGENERATE}"
    )
