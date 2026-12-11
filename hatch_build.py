"""Build hook: package the standard frontend only when it is actually present.

Editable installs and clean clones without `frontend/dist` must not fail. CI and
release builds set GRIDLOOM_REQUIRE_WEB_DIST=1 to make a missing SPA fatal.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, object]) -> None:
        if version != "standard":
            return
        root = Path(self.root)
        source = root / "frontend" / "dist"
        target = root / "src" / "gridloom" / "web_dist"
        require = os.environ.get("GRIDLOOM_REQUIRE_WEB_DIST") == "1"
        if not source.is_dir():
            if target.is_dir():
                # Wheel built from an sdist that already carries web_dist.
                return
            if require:
                raise FileNotFoundError(
                    "GRIDLOOM_REQUIRE_WEB_DIST=1 but frontend/dist is missing; "
                    "run `npm run build` in frontend/ first"
                )
            return
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target)
        build_data.setdefault("force_include", {})[str(target)] = "src/gridloom/web_dist"
