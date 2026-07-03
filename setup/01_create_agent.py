"""
Creează agentul Anthropic Managed Agent și tool-ul custom `fetch_source_page`.
Rulează o singură dată, la instalare. Salvează în .env.local valorile returnate.

Prerequisite:
  pip install anthropic>=0.92.0
  export ANTHROPIC_API_KEY="sk-ant-..."

Rulare:
  python setup/01_create_agent.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anthropic

SCRIPT_DIR = Path(__file__).resolve().parent
SYSTEM_PROMPT_FILE = SCRIPT_DIR / "system_prompt_diplomat.md"


def main() -> int:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("EROARE: ANTHROPIC_API_KEY nu e setat.", file=sys.stderr)
        return 1

    if not SYSTEM_PROMPT_FILE.exists():
        print(f"EROARE: lipseste {SYSTEM_PROMPT_FILE}", file=sys.stderr)
        return 1

    system_prompt = SYSTEM_PROMPT_FILE.read_text(encoding="utf-8")
    print(f"System prompt incarcat: {len(system_prompt):,} caractere")

    client = anthropic.Anthropic(api_key=api_key)

    # 1. Env (defineste sandbox-ul executiei tool-urilor)
    env = client.beta.agents.environments.create(name="diplomat-watcher-env")
    print(f"Environment creat: {env.id}")

    # 2. Memory store (persistenta state.json intre sesiuni)
    mem = client.beta.agents.memory_stores.create(name="watcher-state")
    print(f"Memory store creat: {mem.id}")

    # 3. Agent cu tool custom
    custom_tool = {
        "type": "custom",
        "name": "fetch_source_page",
        "description": (
            "Fetch continut HTML sau PDF de la un URL sursa. "
            "Foloseste doar URL-uri de pe host-urile permise (vezi cloudflare_worker.js)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL absolut"}
            },
            "required": ["url"],
        },
    }

    agent = client.beta.agents.create(
        name="Diplomat Watcher",
        system=system_prompt,
        tools=[custom_tool],
        environment_id=env.id,
        memory_store_ids=[mem.id],
        model="claude-sonnet-4-6",
    )
    print(f"Agent creat: {agent.id} (versiune {agent.version})")

    print()
    print("=" * 72)
    print("  GATA. Copiaza urmatoarele in local_runner/.env.local:")
    print("=" * 72)
    print(f"  WATCHER_AGENT_ID={agent.id}")
    print(f"  WATCHER_ENV_ID={env.id}")
    print(f"  WATCHER_MEMORY_STORE_ID={mem.id}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
