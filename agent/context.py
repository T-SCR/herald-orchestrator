"""Load vault context to ground the agent in current goals and projects."""

import json
from pathlib import Path


def load_context(vault_path: str = "") -> str:
    if not vault_path:
        return ""

    vault = Path(vault_path)
    if not vault.exists():
        return ""

    sections = []

    # North Star — current goals
    ns = vault / "brain" / "North Star.md"
    if ns.exists():
        text = ns.read_text(encoding="utf-8", errors="ignore")[:1500]
        sections.append(f"## Current Goals (from vault)\n{text}")

    # Active projects
    active = vault / "work" / "active"
    if active.is_dir():
        for md in list(active.glob("*.md"))[:5]:
            text = md.read_text(encoding="utf-8", errors="ignore")[:600]
            sections.append(f"## Active: {md.stem}\n{text}")

    return "\n\n".join(sections)
