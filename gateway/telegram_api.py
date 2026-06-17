"""Async Telegram Bot API wrapper."""

import httpx
from typing import Optional


class TelegramAPI:
    def __init__(self, token: str, chat_id: str):
        self.token   = token
        self.chat_id = chat_id
        self.base    = f"https://api.telegram.org/bot{token}"
        self._client = httpx.AsyncClient(timeout=20)

    async def _post(self, endpoint: str, **kwargs) -> dict:
        try:
            r = await self._client.post(f"{self.base}/{endpoint}", json=kwargs)
            return r.json()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _get(self, endpoint: str, params: dict = None) -> dict:
        try:
            r = await self._client.get(f"{self.base}/{endpoint}", params=params)
            return r.json()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def send(self, text: str, keyboard: dict = None) -> Optional[int]:
        """Send a message (auto-chunks if > 4000 chars). Returns last message_id."""
        chunks = self._chunk(text)
        msg_id = None
        for i, chunk in enumerate(chunks):
            payload = {"chat_id": self.chat_id, "text": chunk}
            if keyboard and i == len(chunks) - 1:
                payload["reply_markup"] = keyboard
            result = await self._post("sendMessage", **payload)
            if i == len(chunks) - 1:
                msg_id = result.get("result", {}).get("message_id")
        return msg_id

    async def edit(self, message_id: int, text: str):
        """Edit an existing message in-place (used for live progress)."""
        if not message_id:
            return
        text = text[:4096] if len(text) > 4096 else text
        try:
            await self._post("editMessageText",
                chat_id=self.chat_id, message_id=message_id, text=text)
        except Exception:
            pass

    async def send_buttons(self, text: str, buttons: list) -> Optional[int]:
        """Send a message with inline keyboard buttons."""
        keyboard = {"inline_keyboard": [[
            {"text": b, "callback_data": b.lower()} for b in buttons
        ]]}
        return await self.send(text, keyboard=keyboard)

    async def send_document(self, filename: str, content: str):
        """Send long output as a downloadable text file."""
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{self.base}/sendDocument",
                data={"chat_id": self.chat_id},
                files={"document": (filename, content.encode("utf-8"), "text/plain")},
            )
            return r.json()

    async def typing(self):
        await self._post("sendChatAction", chat_id=self.chat_id, action="typing")

    async def answer_callback(self, callback_id: str):
        await self._post("answerCallbackQuery", callback_query_id=callback_id)

    async def get_updates(self, offset: int) -> list:
        result = await self._get("getUpdates", params={
            "offset": offset,
            "timeout": 10,
            "allowed_updates": ["message", "callback_query"],
        })
        return result.get("result", [])

    def _chunk(self, text: str, size: int = 4000) -> list:
        if len(text) <= size:
            return [text]
        chunks = []
        while text:
            if len(text) <= size:
                chunks.append(text)
                break
            split = text.rfind("\n", 0, size)
            split = split if split > 0 else size
            chunks.append(text[:split])
            text = text[split:].lstrip("\n")
        return chunks
