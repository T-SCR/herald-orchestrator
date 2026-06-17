"""Away / Home mode state — file-based so orchestrator.ps1 can set it too."""

from pathlib import Path


class AwayMode:
    def __init__(self, root: Path):
        self._flag = root / ".orch-away"

    def is_away(self) -> bool:
        return self._flag.exists()

    def set_away(self):
        self._flag.touch()

    def set_home(self):
        self._flag.unlink(missing_ok=True)
