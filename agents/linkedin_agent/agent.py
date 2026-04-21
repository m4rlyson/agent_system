"""
linkedin_agent — LinkedIn content agent for Márlyson Silva.

On-demand post generation:
  run({"action": "post", "topic": "..."})
  → Generates a LinkedIn post in Márlyson's voice

Research is handled exclusively by research_engine (not this agent).
"""

import os
import logging
from typing import Any

from dotenv import load_dotenv

load_dotenv()

from agents.base_agent import BaseAgent

logger = logging.getLogger(__name__)

# ── Identity ──────────────────────────────────────────────────────────────────

MARLYSON_CONTEXT = (
    "Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm "
    "crypto/fintech, Crypto Valley Switzerland, $5–10M/day volume). Grew up in "
    "Nova Iguaçu, Baixada Fluminense, Rio. His conviction: the next generation of "
    "financial infrastructure will be built by people who were never supposed to build it."
)

# ── System prompt ─────────────────────────────────────────────────────────────

POST_SYSTEM = f"""You are the LinkedIn ghostwriter for {MARLYSON_CONTEXT}

Write in Márlyson's voice:
- Bold, direct, grounded in real experience
- Opens with a human hook — never a generic statement or question
- Connects the macro topic to his conviction: the next generation of financial infrastructure will be built by people who were never supposed to build it
- Ends with a strong point of view, not a question
- EN, PT-BR or ES — match the language of the request
- Length: 150–250 words

GENERAL RULES:
- Always reply in the same language the message was sent in
- Start every completed response with ✅
- If the request is unclear, ask one short clarifying question
- Never use corporate filler phrases like "In today's fast-paced world" or "As we navigate..."
"""


class LinkedinAgent(BaseAgent):

    NAME        = "linkedin_agent"
    DESCRIPTION = (
        "LinkedIn content agent: on-demand post generation in Márlyson's "
        "professional voice. Research is handled by research_engine."
    )
    VERSION     = "3.0.0"
    TOOLS       = []
    TRIGGER     = "telegram"

    def __init__(self, config: dict = {}):
        super().__init__(config)

    # ── BaseAgent entry point ─────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "post")

        if action == "post":
            self.validate_payload(payload, ["topic"])
            return self._generate_post(payload)

        raise ValueError(f"Unknown action: {action}")

    # ── On-demand post generation ─────────────────────────────────────────────

    def _generate_post(self, payload: dict) -> str:
        import anthropic, os as _os
        client = anthropic.Anthropic(api_key=_os.environ["ANTHROPIC_API_KEY"])
        resp = client.messages.create(
            model      = "claude-sonnet-4-6",
            max_tokens = 2000,
            system     = POST_SYSTEM,
            messages   = payload.get("history", []) or [
                {"role": "user", "content": payload["topic"]}
            ],
        )
        return resp.content[0].text
