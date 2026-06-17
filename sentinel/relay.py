"""
Watches .orch-events for events relayed from Herald: Sentinel hooks.
Sentinel hooks append newline-delimited JSON; this reads, routes, then clears.
"""

import asyncio
import json
from pathlib import Path


class SentinelRelay:
    def __init__(self, router, root: Path):
        self.router      = router
        self.events_path = root / ".orch-events"

    async def watch_loop(self):
        while True:
            try:
                if self.events_path.exists():
                    content = self.events_path.read_text(encoding="utf-8", errors="ignore")
                    lines   = [l.strip() for l in content.splitlines() if l.strip()]
                    if lines:
                        self.events_path.write_text("", encoding="utf-8")
                        for line in lines:
                            try:
                                event = json.loads(line)
                                await self.router.handle_sentinel_event(event)
                            except json.JSONDecodeError:
                                pass
            except Exception:
                pass
            await asyncio.sleep(1)
