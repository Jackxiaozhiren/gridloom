"""Guards the naming contract: one brand, no leftovers from earlier drafts."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANNED = "table" + "craft"

SKIP_DIRS = {
    ".git",
    ".venv",
    ".pytest-tmp",
    "node_modules",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

TEXT_SUFFIXES = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".json",
    ".toml",
    ".md",
    ".css",
    ".html",
    ".txt",
    ".yml",
    ".yaml",
    ".cfg",
    ".ini",
    ".sh",
    ".example",
    ".csv",
}


def iter_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.is_file() and (path.suffix.lower() in TEXT_SUFFIXES or path.name.startswith(".")):
            files.append(path)
    return files


def test_no_placeholder_brand_in_any_source_file():
    pattern = re.compile(BANNED, re.IGNORECASE)
    offenders = []
    for path in iter_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if pattern.search(text) or pattern.search(path.name):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"leftover placeholder brand in: {offenders}"


def test_package_metadata_uses_gridloom():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["name"] == "gridloom"
    assert pyproject["project"]["scripts"]["gridloom"] == "gridloom.cli:main"

    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "gridloom-web"

    assert (ROOT / "src" / "gridloom").is_dir()


def test_runtime_defaults_match_the_contract():
    sys.path.insert(0, str(ROOT / "src"))
    from gridloom.config import DEFAULT_PORTS, ENV_PREFIX, Settings

    assert ENV_PREFIX == "GRIDLOOM_"
    assert DEFAULT_PORTS["api"] == 8000
    assert DEFAULT_PORTS["web"] == 5173
    assert Settings().port == 8000


def test_demo_build_is_pinned_to_static_mode():
    env_file = ROOT / "frontend" / ".env.demo"
    assert "VITE_DEMO_MODE=static" in env_file.read_text(encoding="utf-8")

    wrangler = (ROOT / "frontend" / "wrangler.toml").read_text(encoding="utf-8")
    assert 'name = "gridloom-demo"' in wrangler
    assert 'pages_build_output_dir = "dist-demo"' in wrangler


def test_cli_help_is_on_brand():
    result = subprocess.run(
        [sys.executable, "-m", "gridloom", "--help"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0
    assert "gridloom" in result.stdout
    assert BANNED not in result.stdout.lower()
    for command in ("serve", "run", "bench", "config"):
        assert command in result.stdout
