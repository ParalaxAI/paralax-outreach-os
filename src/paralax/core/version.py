"""Running code version: git SHA + package version. Shown on the dashboard and stamped into heartbeats."""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache

from paralax import __version__


@lru_cache(maxsize=1)
def code_version() -> str:
    sha = os.environ.get("PARALAX_GIT_SHA")
    if not sha:
        try:
            sha = subprocess.run(  # noqa: S603
                ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sha = ""
    return f"{__version__}+{sha or 'nogit'}"
