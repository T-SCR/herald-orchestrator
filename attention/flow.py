"""Are you there? attention flow — timer, push, snooze."""

import asyncio
from pathlib import Path


class AttentionFlow:
    def __init__(self, tg, root: Path, wait_seconds: int = 45):
        self.tg           = tg
        self._snooze      = root / ".orch-snooze"
        self._active      = False
        self._elapsed     = 0
        self._interval    = wait_seconds
        self._snooze_mins = 10 * 60  # 10 minutes
        self._snooze_remaining = 0

    def start(self):
        """Start the attention timer — call when Claude is waiting for reply."""
        self._active   = True
        self._elapsed  = 0
        self._snooze.unlink(missing_ok=True)

    def cancel(self):
        """Cancel timer — call when user responds locally or via Telegram."""
        self._active  = False
        self._elapsed = 0
        self._snooze.unlink(missing_ok=True)

    def snooze(self):
        """Snooze for 10 minutes — no pasting, just silence."""
        self._active           = False
        self._elapsed          = 0
        self._snooze_remaining = self._snooze_mins

    async def tick_loop(self):
        """1-second heartbeat — drives timer and snooze countdown."""
        while True:
            await asyncio.sleep(1)

            # Snooze countdown
            if self._snooze_remaining > 0:
                self._snooze_remaining -= 1
                continue

            if not self._active:
                continue

            # Check for external snooze (from file, set by orchestrator.ps1)
            if self._snooze.exists():
                self._snooze.unlink(missing_ok=True)
                self.snooze()
                continue

            self._elapsed += 1
            if self._elapsed >= self._interval:
                self._elapsed = 0
                await self.tg.send_buttons(
                    "Are you there? Claude is still waiting.",
                    ["Yes", "Snooze"]
                )
