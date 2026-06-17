"""
Routes incoming Telegram messages and Sentinel events to the right handler.

Telegram messages:
  /leaving, /home   — away mode toggle
  /status, /help    — info commands
  /clear            — reset agent history
  /task <desc>      — autonomous agent mode
  /stop             — cancel running agent
  !<cmd>            — remote terminal (fast, no AI)
  yes/no/approve/deny/snooze  — paste into Claude terminal
  free text         — send to Claude agent

Sentinel events (from .orch-events):
  question / permission / input / done / submit / session_start
"""

import asyncio
import subprocess
from pathlib import Path

from gateway.telegram_api import TelegramAPI
from away.mode import AwayMode
from attention.flow import AttentionFlow
from terminal.shell import Shell
from agent.runner import AgentRunner


PASTE_REPLIES = {
    "yes": "yes", "y": "yes", "approve": "yes",
    "no": "no",  "n": "no",  "deny": "no",
    "ok": "ok",
}


class MessageRouter:
    def __init__(self, tg: TelegramAPI, away: AwayMode, attention: AttentionFlow,
                 config: dict, root: Path):
        self.tg        = tg
        self.away      = away
        self.attention = attention
        self.config    = config
        self.root      = root
        self.shell     = Shell(tg)
        self.agent     = AgentRunner(tg, config, root)
        self._busy     = False

    # ── Telegram messages ──────────────────────────────────────────────────────

    async def handle(self, text: str):
        text = text.strip()
        t    = text.lower()

        # Any reply cancels the attention timer
        self.attention.cancel()

        # ── Mode control ───────────────────────────────────────────────────
        if t in ("/leaving", "/leaving-home", "leaving"):
            self.away.set_away()
            await self.tg.send("Away mode ON. All Claude events will push here.")
            return

        if t in ("/home", "/iam-at-home", "home"):
            self.away.set_home()
            await self.tg.send("Home mode ON. Claude events play locally.")
            return

        # ── Info commands ──────────────────────────────────────────────────
        if t == "/status":
            await self._send_status()
            return

        if t == "/help":
            await self._send_help()
            return

        # ── Agent control ──────────────────────────────────────────────────
        if t == "/clear":
            self.agent.clear_history()
            await self.tg.send("Agent history cleared.")
            return

        if t == "/stop":
            await self.agent.cancel()
            await self.tg.send("Agent stopped.")
            self._busy = False
            return

        # ── Snooze ─────────────────────────────────────────────────────────
        if t in ("snooze", "later"):
            self.attention.snooze()
            await self.tg.send("Snoozed for 10 minutes.")
            return

        # ── Paste into Claude terminal (button taps or shorthand) ──────────
        if t in PASTE_REPLIES:
            normalised = PASTE_REPLIES[t]
            success    = _paste_to_terminal(normalised)
            status     = "Pasted into Claude terminal." if success else "Claude terminal not found."
            await self.tg.send(status)
            return

        # ── Remote terminal fast path ──────────────────────────────────────
        if text.startswith("!"):
            cmd = text[1:].strip()
            if cmd:
                await self.shell.run(cmd)
            return

        # ── Autonomous task ────────────────────────────────────────────────
        if t.startswith("/task "):
            prompt = text[6:].strip()
            if not prompt:
                await self.tg.send("Usage: /task <description of what you want done>")
                return
            if self._busy:
                await self.tg.send("Agent already running. Send /stop to cancel.")
                return
            self._busy = True
            try:
                await self.agent.run(prompt, autonomous=True)
            finally:
                self._busy = False
            return

        # ── Free text → agent ──────────────────────────────────────────────
        if self._busy:
            await self.tg.send("Agent is running. Send /stop to cancel or wait.")
            return
        self._busy = True
        try:
            await self.agent.run(text)
        finally:
            self._busy = False

    # ── Sentinel events ────────────────────────────────────────────────────────

    async def handle_sentinel_event(self, event: dict):
        """Called by SentinelRelay when Sentinel fires a hook event."""
        evt  = event.get("event", "")
        msg  = event.get("message", "")

        # User typed locally — cancel attention flow
        if evt == "submit":
            self.attention.cancel()
            return

        # Session started notification
        if evt == "session_start":
            if self.away.is_away():
                await self.tg.send("Claude Code session started.")
            return

        # Claude stopped — only push to Telegram in away mode
        if not self.away.is_away():
            return

        titles = {
            "question":   "Claude has a question",
            "permission": "Claude needs authorization",
            "input":      "Claude needs your input",
            "done":       "Claude finished",
        }
        buttons = {
            "question":   ["Yes", "No", "Snooze"],
            "permission": ["Approve", "Deny", "Snooze"],
            "input":      ["OK", "Snooze"],
            "done":       ["Reply", "Snooze"],
        }
        title   = titles.get(evt, "Claude stopped")
        btns    = buttons.get(evt, ["Reply", "Snooze"])
        body    = f"{title}\n\n{msg.strip()}" if msg.strip() else title

        await self.tg.send_buttons(body, btns)

        # Start attention flow for events needing a response
        if evt in ("question", "permission", "input"):
            self.attention.start()

    # ── Helpers ────────────────────────────────────────────────────────────────

    async def _send_status(self):
        mode  = "AWAY" if self.away.is_away() else "HOME"
        agent = "running" if self._busy else "idle"
        await self.tg.send(
            f"Herald: Orchestrator\n"
            f"Mode  : {mode}\n"
            f"Agent : {agent}\n"
            f"Shell : {self.shell.cwd}"
        )

    async def _send_help(self):
        await self.tg.send(
            "Herald: Orchestrator\n\n"
            "Mode:\n"
            "  /leaving   — away mode ON\n"
            "  /home      — home mode ON\n\n"
            "Agent:\n"
            "  <message>  — chat with Claude\n"
            "  /task <x>  — autonomous task (Claude works unattended)\n"
            "  /stop      — cancel running agent\n"
            "  /clear     — reset conversation\n\n"
            "Terminal (no AI):\n"
            "  !<cmd>     — run PowerShell instantly\n"
            "  !cd <path> — change working directory\n\n"
            "Replies (paste into Claude):\n"
            "  yes / no / approve / deny / ok\n\n"
            "  /status — current state"
        )


def _paste_to_terminal(text: str) -> bool:
    """Paste text + Enter into the active Claude Code terminal window."""
    script = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System; using System.Runtime.InteropServices;
public class WF {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
}
"@
$targets = @("WindowsTerminal","claude","powershell","bash")
$win = $null
foreach ($t in $targets) {
    $p = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and ($_.Name -match $t -or $_.MainWindowTitle -match $t) } | Select-Object -First 1
    if ($p) { $win = $p; break }
}
if ($win) {
    [WF]::ShowWindow($win.MainWindowHandle, 9) | Out-Null
    [WF]::SetForegroundWindow($win.MainWindowHandle) | Out-Null
    Start-Sleep -Milliseconds 300
    [System.Windows.Forms.Clipboard]::SetText("PASTE_TEXT")
    [System.Windows.Forms.SendKeys]::SendWait("^v")
    Start-Sleep -Milliseconds 150
    [System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
    Write-Host "ok"
} else { Write-Host "nope" }
""".replace("PASTE_TEXT", text.replace('"', '`"'))

    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=10,
        )
        return "ok" in r.stdout
    except Exception:
        return False
