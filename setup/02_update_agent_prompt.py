"""
Actualizează system prompt-ul agentului existent (creează versiune nouă).

Folosește ATUNCI când modifici system_prompt_diplomat.md și vrei ca următoarele
sesiuni să folosească promptul actualizat.

Sesiunile DEJA RULATE NU sunt afectate (au snapshot-ul versiunii pinned la
momentul creării). Sesiunile NOI iau automat ultima versiune.

Prerequisite:
  pip install anthropic>=0.92.0
  $env:ANTHROPIC_API_KEY  = "sk-ant-..."
  $env:WATCHER_AGENT_ID   = "agent_..."

Rulare (din folderul setup/):
  python 02_update_agent_prompt.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import anthropic

SCRIPT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT_FILE = SCRIPT_DIR / "system_prompt_diplomat.md"


def main() -> int:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    agent_id = os.environ.get("WATCHER_AGENT_ID")

    if not api_key:
        print("EROARE: ANTHROPIC_API_KEY nu e setat.", file=sys.stderr)
        return 1
    if not agent_id:
        print("EROARE: WATCHER_AGENT_ID nu e setat.", file=sys.stderr)
        return 1

    if not SYSTEM_PROMPT_FILE.exists():
        print(f"EROARE: lipsește {SYSTEM_PROMPT_FILE}", file=sys.stderr)
        return 1

    system_prompt = SYSTEM_PROMPT_FILE.read_text(encoding="utf-8")
    print(f"System prompt încărcat: {len(system_prompt):,} caractere")

    client = anthropic.Anthropic(api_key=api_key)

    current = client.beta.agents.retrieve(agent_id=agent_id)
    print(f"Agent actual: {current.name}")
    print(f"  versiunea curentă: {current.version}")

    # IMPORTANT: agents.update reset-ează câmpurile nepasate la default.
    # Trebuie să re-pasăm tools + skills + mcp_servers ca să nu le pierdem.
    updated = client.beta.agents.update(
        agent_id=agent_id,
        version=current.version,
        system=system_prompt,
        tools=current.tools,
        skills=current.skills,
        mcp_servers=current.mcp_servers,
    )

    print()
    print("=" * 72)
    print("  GATA. Versiune nouă publicată.")
    print("=" * 72)
    print(f"  agent_id        = {updated.id}")
    print(f"  versiune nouă   = {updated.version}")
    print(f"  versiune veche  = {current.version}")
    print()
    print("Următoarele sesiuni vor folosi versiunea nouă (default: latest).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
