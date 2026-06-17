"""
Remote terminal — the !cmd fast path.
No AI in the loop: instant PowerShell execution, output back to Telegram.
"""

import asyncio
import subprocess
from pathlib import Path

DANGEROUS = [
    "rm -rf", "rmdir /s", "del /f /s", "del /s /f",
    "format ", "diskpart", "drop table", "drop database",
    "git push --force", "git push -f",
    "reset --hard", "checkout -- .",
]


class Shell:
    def __init__(self, tg):
        self.tg  = tg
        self.cwd = str(Path.home())

    async def run(self, cmd: str):
        """Execute PowerShell command, send result to Telegram."""
        stripped = cmd.strip()

        # cd — track working directory across commands
        if stripped.lower().startswith("cd "):
            target = stripped[3:].strip().strip('"').strip("'")
            try:
                path = Path(target) if Path(target).is_absolute() else Path(self.cwd) / target
                resolved = str(path.resolve())
                if Path(resolved).is_dir():
                    self.cwd = resolved
                    await self.tg.send(f"cwd: {self.cwd}")
                else:
                    await self.tg.send(f"Directory not found: {resolved}")
            except Exception as e:
                await self.tg.send(f"cd error: {e}")
            return

        # Block dangerous commands — send confirm button first
        cmd_lower = stripped.lower()
        for danger in DANGEROUS:
            if danger in cmd_lower:
                await self.tg.send_buttons(
                    f"Dangerous command detected:\n\n{stripped}\n\nRun it?",
                    ["Confirm-Run", "Cancel"]
                )
                return

        await self.tg.typing()
        header    = f"$ {stripped[:80]}"
        msg_id    = await self.tg.send(header)

        try:
            cwd = self.cwd if Path(self.cwd).is_dir() else str(Path.home())
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", stripped],
                capture_output=True, text=True, timeout=60, cwd=cwd,
            )
            out = (result.stdout + result.stderr).strip() or "(no output)"
        except subprocess.TimeoutExpired:
            out = "Timed out after 60s."
        except Exception as e:
            out = f"Error: {e}"

        full = f"{header}\n\n{out}"

        if len(out) > 3800:
            await self.tg.send_document("output.txt", out)
            if msg_id:
                await self.tg.edit(msg_id, f"{header}\n\n(output too long — sent as file)")
        else:
            if msg_id:
                await self.tg.edit(msg_id, full)
