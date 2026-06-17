"""
Claude agent runner.
Primary path: claude-agent-sdk (full Claude Code capabilities).
Fallback: raw Anthropic SDK with manual tool loop (4 core tools).
"""

import asyncio
import json
import os
import subprocess
from pathlib import Path

SYSTEM_BASE = """You are Claude, running as Sharat's personal agent via Telegram with full access to his Windows laptop.

About Sharat:
- Monash University student, startup founder (FoundAI / Monash Startup Sprint 2026)
- Targeting AI Engineer internships, actively building portfolio
- GitHub: T-SCR | Email: sharatchandrareddy2005@gmail.com
- Active projects: Claude Herald (Sentinel + Orchestrator), Monash Startup Sprint 2026, Portfolio Website

Guidelines:
- Concise — this is Telegram, not a document editor
- For multi-step work: do it, then summarise in 2-3 sentences at the end
- Use code blocks for command output
- Confirm before any destructive ops (delete, force push, overwrite uncommitted work)
- Default working directory: C:\\Users\\tscr
"""


class AgentRunner:
    def __init__(self, tg, config: dict, root: Path):
        self.tg     = tg
        self.config = config
        self.root   = root
        self._task  = None      # current asyncio Task, for cancellation

    def clear_history(self):
        pass  # SDK manages history per query() call

    async def cancel(self):
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def run(self, prompt: str, autonomous: bool = False):
        await self.tg.typing()
        msg_id = await self.tg.send("...")

        # Load vault context
        vault_path = self.config.get("vault", {}).get("path", "")
        try:
            from agent.context import load_context
            context = load_context(vault_path)
            system  = SYSTEM_BASE + ("\n\n" + context if context else "")
        except Exception:
            system = SYSTEM_BASE

        max_turns = self.config.get("agent", {}).get("max_turns", 50) if autonomous else 20
        progress_every = self.config.get("agent", {}).get("autonomous_progress_every", 5)

        async def _run():
            try:
                sdk_ok = await self._run_sdk(prompt, system, msg_id, autonomous,
                                             max_turns, progress_every)
                if not sdk_ok:
                    await self._run_fallback(prompt, system, msg_id)
            except asyncio.CancelledError:
                await self.tg.send("Task cancelled.")
                raise
            except Exception as e:
                await self.tg.edit(msg_id, f"Error: {e}")

        self._task = asyncio.create_task(_run())
        await self._task

    async def _run_sdk(self, prompt, system, msg_id, autonomous,
                       max_turns, progress_every) -> bool:
        """Use claude-agent-sdk (full Claude Code capabilities)."""
        try:
            from claude_agent_sdk import query, ClaudeAgentOptions
        except ImportError:
            return False

        step       = 0
        final_text = ""

        options = ClaudeAgentOptions(
            system_prompt=system,
            permission_mode="acceptEdits",
            max_turns=max_turns,
        )

        try:
            async for message in query(prompt=prompt, options=options):
                mtype = type(message).__name__
                if mtype != "AssistantMessage":
                    continue

                for block in message.content:
                    btype = type(block).__name__
                    if btype == "TextBlock" and getattr(block, "text", ""):
                        final_text = block.text
                        await self.tg.edit(msg_id, final_text)

                    elif btype == "ToolUseBlock":
                        step += 1
                        inp     = getattr(block, "input", {})
                        preview = json.dumps(inp)[:120].replace('"', "")
                        status  = f"Step {step}: {block.name}\n{preview}"
                        await self.tg.edit(msg_id, status)

                        if autonomous and step % progress_every == 0:
                            await self.tg.send(f"Progress — {step} steps complete, still working...")

        except Exception as e:
            await self.tg.edit(msg_id, f"Agent error: {e}")
            return True

        if not final_text:
            await self.tg.edit(msg_id, "(done)")
        return True

    async def _run_fallback(self, prompt: str, system: str, msg_id: int):
        """Fallback: raw Anthropic SDK with manual tool_use loop."""
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            await self.tg.edit(
                msg_id,
                "claude-agent-sdk not installed and ANTHROPIC_API_KEY not set.\n\n"
                "Install SDK: C:\\Python313\\python.exe -m pip install claude-agent-sdk\n"
                "Or set key: $env:ANTHROPIC_API_KEY = 'sk-ant-...'"
            )
            return

        try:
            import anthropic
        except ImportError:
            await self.tg.edit(msg_id, "anthropic package not installed.")
            return

        client  = anthropic.Anthropic(api_key=api_key)
        history = [{"role": "user", "content": prompt}]
        tools   = [
            {"name": "bash", "description": "Run PowerShell command on laptop",
             "input_schema": {"type": "object",
                              "properties": {"command": {"type": "string"}},
                              "required": ["command"]}},
            {"name": "read_file", "description": "Read file content",
             "input_schema": {"type": "object",
                              "properties": {"path": {"type": "string"}},
                              "required": ["path"]}},
            {"name": "write_file", "description": "Write file",
             "input_schema": {"type": "object",
                              "properties": {"path": {"type": "string"},
                                             "content": {"type": "string"}},
                              "required": ["path", "content"]}},
            {"name": "list_dir", "description": "List directory",
             "input_schema": {"type": "object",
                              "properties": {"path": {"type": "string"}},
                              "required": ["path"]}},
        ]
        step = 0
        while True:
            response = client.messages.create(
                model=self.config.get("agent", {}).get("model", "claude-sonnet-4-6"),
                max_tokens=8096, system=system, tools=tools, messages=history,
            )
            history.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "end_turn":
                parts = [b.text for b in response.content if hasattr(b, "text")]
                final = "\n".join(parts).strip() or "(done)"
                await self.tg.edit(msg_id, final)
                return

            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                step += 1
                await self.tg.edit(msg_id, f"Step {step}: {block.name}")

                out = _exec_tool(block.name, block.input)
                results.append({"type": "tool_result",
                                 "tool_use_id": block.id, "content": out})
            history.append({"role": "user", "content": results})


def _exec_tool(name: str, inputs: dict) -> str:
    if name == "bash":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-Command", inputs["command"]],
                capture_output=True, text=True, timeout=60,
                cwd=str(Path.home()),
            )
            out = (r.stdout + r.stderr).strip() or "(no output)"
            return out[:3000] + ("\n...(truncated)" if len(out) > 3000 else "")
        except subprocess.TimeoutExpired:
            return "Timed out after 60s."
        except Exception as e:
            return f"Error: {e}"

    elif name == "read_file":
        try:
            content = Path(inputs["path"]).read_text(encoding="utf-8", errors="replace")
            return content[:3000] + ("\n...(truncated)" if len(content) > 3000 else "")
        except Exception as e:
            return f"Error: {e}"

    elif name == "write_file":
        try:
            p = Path(inputs["path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(inputs["content"], encoding="utf-8")
            return f"Written: {inputs['path']} ({len(inputs['content'])} chars)"
        except Exception as e:
            return f"Error: {e}"

    elif name == "list_dir":
        try:
            items = sorted(Path(inputs["path"]).iterdir(),
                           key=lambda x: (not x.is_dir(), x.name.lower()))
            lines = [f"{'[D]' if i.is_dir() else '[F]'} {i.name}" for i in items[:100]]
            return "\n".join(lines) or "(empty)"
        except Exception as e:
            return f"Error: {e}"

    return f"Unknown tool: {name}"
