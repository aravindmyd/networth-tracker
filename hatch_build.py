"""Hatch build hook: build the React SPA and bundle it with migrations into the wheel.

Set ``WT_SKIP_WEB_BUILD=1`` when ``apps/web/dist`` has already been built (for example in a
multi-stage Docker build) to skip running npm.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name != "wheel":
            return
        web_dir = Path(self.root) / "apps" / "web"
        if os.environ.get("WT_SKIP_WEB_BUILD") != "1":
            if not (web_dir / "node_modules").is_dir():
                subprocess.run(["npm", "ci"], cwd=web_dir, check=True)
            subprocess.run(["npm", "run", "build"], cwd=web_dir, check=True)
        dist = web_dir / "dist"
        if not (dist / "index.html").is_file():
            raise RuntimeError(
                "Built SPA not found at apps/web/dist. Run `npm run build` in apps/web or unset "
                "WT_SKIP_WEB_BUILD so the build hook can build it."
            )
        build_data.setdefault("force_include", {})
        build_data["force_include"][str(dist)] = "wealthtracker/static"
