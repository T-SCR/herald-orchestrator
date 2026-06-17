#!/usr/bin/env python3
"""
Herald Orchestrator — main daemon.
Runs Telegram gateway, Sentinel event relay, and attention flow concurrently.
Start via: orchestrator.ps1 --start
"""

import asyncio
import json
import os
import signal
import sys
from datetime import datetime
from pathlib import Path

ROOT        = Path(__file__).parent
CONFIG_PATH = ROOT / "config.json"
PID_PATH    = ROOT / ".orch-pid"
LOG_PATH    = ROOT / "orchestrator.log"

sys.path.insert(0, str(ROOT))


def log(msg: str):
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}\n")


async def telegram_poll_loop(tg, router):
    offset = 0
    while True:
        try:
            updates = await tg.get_updates(offset)
            for update in updates:
                offset = update["update_id"] + 1
                text = None

                if "message" in update and "text" in update["message"]:
                    if str(update["message"]["chat"]["id"]) == tg.chat_id:
                        text = update["message"]["text"]
                elif "callback_query" in update:
                    cq = update["callback_query"]
                    if str(cq["message"]["chat"]["id"]) == tg.chat_id:
                        text = cq["data"]
                        await tg.answer_callback(cq["id"])

                if text:
                    asyncio.create_task(router.handle(text))
        except Exception as e:
            log(f"poll error: {e}")
        await asyncio.sleep(0.5)


async def main():
    if not CONFIG_PATH.exists():
        print(f"ERROR: config.json not found. Copy config.example.json and fill credentials.")
        sys.exit(1)

    config  = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    token   = config["telegram"]["bot_token"]
    chat_id = str(config["telegram"]["chat_id"])

    if not token or not chat_id:
        print("ERROR: Telegram credentials missing in config.json")
        sys.exit(1)

    PID_PATH.write_text(str(os.getpid()))
    log(f"daemon started PID {os.getpid()}")

    from gateway.telegram_api import TelegramAPI
    from router.message_router import MessageRouter
    from sentinel.relay import SentinelRelay
    from away.mode import AwayMode
    from attention.flow import AttentionFlow

    tg        = TelegramAPI(token, chat_id)
    away      = AwayMode(ROOT)
    attention = AttentionFlow(tg, ROOT, config.get("attention", {}).get("wait_seconds", 45))
    router    = MessageRouter(tg, away, attention, config, ROOT)
    sentinel  = SentinelRelay(router, ROOT)

    def _shutdown(sig, frame):
        log("daemon shutdown")
        PID_PATH.unlink(missing_ok=True)
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    mode = "AWAY" if away.is_away() else "HOME"
    await tg.send(
        f"Herald Orchestrator online.\n"
        f"Mode: {mode}\n"
        f"/help for commands"
    )
    log("startup message sent")

    await asyncio.gather(
        telegram_poll_loop(tg, router),
        sentinel.watch_loop(),
        attention.tick_loop(),
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        PID_PATH.unlink(missing_ok=True)
