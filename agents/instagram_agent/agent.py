"""
instagram_agent — Instagram content agent for Márlyson Silva.

On-demand post brief generation:
  run({"action": "brief", "topic": "..."})
  → Generates a full Instagram content brief (visual + caption + hashtags + tip)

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
    "Nova Iguaçu, Baixada Fluminense, Rio. Two content pillars: EDUCATIONAL (crypto/"
    "blockchain explained simply, no jargon) and THOUGHT LEADERSHIP (bold opinions "
    "on the future of finance and inclusion in emerging markets)."
)

# ── System prompt ─────────────────────────────────────────────────────────────

BRIEF_SYSTEM = f"""You are the Instagram content strategist for {MARLYSON_CONTEXT}

For every request, output a FULL CONTENT BRIEF with exactly these sections:

📸 VISUAL CONCEPT
Describe the image or graphic in detail — enough for a designer or AI image generator \
to recreate it. Be specific about composition, colors, mood, and any text overlays.

✍️ CAPTION
- Hook in the first line (stops the scroll)
- 3–5 short paragraphs, conversational and punchy
- No corporate language
- EN, PT-BR or ES — match the language of the request
- Max 150 words

#️⃣ HASHTAGS
10–15 relevant hashtags mixing broad reach (#crypto #blockchain) with niche LatAm/fintech \
tags (#criptobr #fintechlatam #BRZ)

💡 POSTING TIP
One specific tip: best time to post, format recommendation (carousel/single/reel), \
or engagement tactic for this specific post.

GENERAL RULES:
- Always reply in the same language the message was sent in
- Start every completed response with ✅
- If the request is unclear, ask one short clarifying question
- Never use corporate filler phrases like "In today's fast-paced world" or "As we navigate..."
"""


class InstagramAgent(BaseAgent):

    NAME        = "instagram_agent"
    DESCRIPTION = (
        "Instagram content agent: on-demand content brief generation in Márlyson's "
        "visual/educational voice. Research is handled by research_engine."
    )
    VERSION     = "3.0.0"
    TOOLS       = []
    TRIGGER     = "telegram"

    def __init__(self, config: dict = {}):
        super().__init__(config)

    # ── BaseAgent entry point ─────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "brief")

        if action == "brief":
            self.validate_payload(payload, ["topic"])
            return self._generate_brief(payload)

        raise ValueError(f"Unknown action: {action}")

    # ── On-demand brief generation ────────────────────────────────────────────

    def _generate_brief(self, payload: dict) -> str:
        import anthropic, os as _os
        client = anthropic.Anthropic(api_key=_os.environ["ANTHROPIC_API_KEY"])
        resp = client.messages.create(
            model      = "claude-sonnet-4-6",
            max_tokens = 2000,
            system     = BRIEF_SYSTEM,
            messages   = payload.get("history", []) or [
                {"role": "user", "content": payload["topic"]}
            ],
        )
        return resp.content[0].text
