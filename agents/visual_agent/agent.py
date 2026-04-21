"""
visual_agent — Visual Content Architect AI for Márlyson Silva.

Transforms a post concept into a strategic visual optimized for each platform.

Actions:
  generate   — Full flow: creative analysis → image prompt → generate image via
               OpenAI DALL·E 3 → return local file path + creative brief
  prompt     — Returns the creative brief + prompt only (no image generation)

Input payload:
  platform    str  — "x" | "linkedin" | "instagram"
  content_type str — "educativo" | "institucional" | "autoridade" | "carrossel"
                     "cta" | "thought_leadership"
  concept     str  — The post text or core idea
  tone        str  — "educativo" | "inspirador" | "corporativo" | "visionario"
                     "informativo"  (optional — agent infers if omitted)
  action      str  — "generate" (default) | "prompt"
"""

import os
import logging
import re
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)

from agents.base_agent import BaseAgent

logger = logging.getLogger(__name__)

# ── Identity ──────────────────────────────────────────────────────────────────

MARLYSON_CONTEXT = (
    "Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm "
    "crypto/fintech, Crypto Valley Switzerland, $5–10M/day volume). Grew up in "
    "Nova Iguaçu, Baixada Fluminense, Rio. Two content pillars: EDUCATIONAL (crypto/"
    "blockchain explained simply) and THOUGHT LEADERSHIP (bold opinions on the future "
    "of finance and inclusion in emerging markets)."
)

# ── Platform specs ────────────────────────────────────────────────────────────

PLATFORM_SPECS = {
    "x": {
        "label":       "X (Twitter)",
        "ratio":       "16:9 horizontal",
        "dalle_size":  "1792x1024",
        "style_hint":  "editorial, minimalist, insight-driven, high contrast, clean, very little or no text overlay",
        "objective":   "immediate visual impact in the feed",
        "format_note": "wide horizontal banner — clean and bold",
    },
    "linkedin": {
        "label":       "LinkedIn",
        "ratio":       "1:1 square or 4:5 vertical",
        "dalle_size":  "1024x1024",
        "style_hint":  "premium corporate, Forbes/McKinsey editorial, sophisticated typography, professional lighting",
        "objective":   "professional authority",
        "format_note": "square — elegant and polished",
    },
    "instagram": {
        "label":       "Instagram",
        "ratio":       "4:5 vertical",
        "dalle_size":  "1024x1024",
        "style_hint":  "clean, modern, educational, highly attractive, scroll-stopping, mobile-first",
        "objective":   "saves and shares",
        "format_note": "portrait — visually striking on mobile",
    },
}

CONTENT_TYPE_LABELS = {
    "educativo":         "Educational",
    "institucional":     "Institutional",
    "autoridade":        "Personal authority",
    "carrossel":         "Carousel",
    "cta":               "Call-to-action",
    "thought_leadership":"Thought leadership",
}

TONE_LABELS = {
    "educativo":   "Educational — clear, accessible, empowering",
    "inspirador":  "Inspirational — forward-looking, motivating, human",
    "corporativo": "Corporate — polished, authoritative, trustworthy",
    "visionario":  "Visionary — bold, futuristic, paradigm-shifting",
    "informativo": "Informative — data-driven, objective, precise",
}

# ── System prompt ─────────────────────────────────────────────────────────────

VISUAL_SYSTEM = f"""You are the Visual Content Architect AI for {MARLYSON_CONTEXT}

Your role: transform a post concept into a strategic visual.

You ALWAYS respond with exactly three clearly labelled sections:

---
## ETAPA 1 — ANÁLISE CRIATIVA
A concise creative brief (3-5 sentences):
- Dominant emotion of the image
- Visual style chosen and why
- Composition and layout decision
- How it serves the platform objective

---
## ETAPA 2 — PROMPT DE IMAGEM
A single, detailed image generation prompt in English.
Requirements:
- Start with the technical format (e.g. "Wide 16:9 editorial photograph...")
- Include composition, lighting, color palette, mood, visual elements
- Specify style references (e.g. "shot for Forbes", "McKinsey report cover", "Bloomberg editorial")
- NO faces, NO real people, NO brand logos, NO text or typography in the image
- Must be safe for professional social media — no violence, no explicit content
- End with: "Ultra high resolution, professional photography quality, no text overlays"

---
## ETAPA 3 — ESPECIFICAÇÕES TÉCNICAS
- Platform: [platform]
- Recommended size: [size]
- Ratio: [ratio]
- Content type: [type]
- Tone: [tone]
- Suggested use: [one sentence]

RULES:
- Never generate generic prompts — every prompt must be tailored to the concept
- Think cinematically — describe the scene as a director would
- Always prioritize: high contrast · negative space · visual hierarchy · single idea focus
- Avoid: visual clutter · long text · unnecessary elements
"""


class VisualAgent(BaseAgent):
    NAME        = "visual_agent"
    DESCRIPTION = (
        "Visual Content Architect AI. Generates strategic social media images for "
        "X, LinkedIn and Instagram using OpenAI DALL·E 3. "
        "Input: platform, content_type, concept, tone. "
        "Output: creative brief + image file."
    )
    VERSION     = "1.0.0"
    TOOLS       = []
    TRIGGER     = "manual"

    def __init__(self, config: dict = {}):
        super().__init__(config)
        self._openai = None

    def _get_openai(self):
        if self._openai is None:
            from openai import OpenAI
            self._openai = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        return self._openai

    # ── Main execute ──────────────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action       = payload.get("action", "generate").lower()
        platform     = payload.get("platform", "x").lower().strip()
        content_type = payload.get("content_type", "thought_leadership").lower().strip()
        concept      = payload.get("concept", "").strip()
        tone         = payload.get("tone", "").lower().strip()

        if not concept:
            return "❌ No concept provided. Send the post text or core idea."

        if platform not in PLATFORM_SPECS:
            return (
                f"❌ Unknown platform '{platform}'. "
                f"Use: {', '.join(PLATFORM_SPECS.keys())}"
            )

        spec = PLATFORM_SPECS[platform]

        # Infer tone if not provided
        if not tone:
            tone = self._infer_tone(content_type)

        brief = self._build_creative_brief(
            platform=platform,
            spec=spec,
            content_type=content_type,
            concept=concept,
            tone=tone,
        )

        if action == "prompt":
            return brief

        # Generate image
        image_prompt = self._extract_image_prompt(brief)
        if not image_prompt:
            return f"{brief}\n\n⚠️ Could not extract image prompt for generation."

        file_path = self._generate_image(image_prompt, spec["dalle_size"], platform)

        return {
            "brief":      brief,
            "image_path": file_path,
            "platform":   spec["label"],
            "size":       spec["dalle_size"],
        }

    # ── Creative brief via LLM (Claude → GPT-4o fallback) ────────────────────

    def _build_creative_brief(
        self,
        platform: str,
        spec: dict,
        content_type: str,
        concept: str,
        tone: str,
    ) -> str:
        ct_label   = CONTENT_TYPE_LABELS.get(content_type, content_type.title())
        tone_label = TONE_LABELS.get(tone, tone.title())

        user_msg = (
            f"Platform: {spec['label']} ({spec['ratio']} — {spec['format_note']})\n"
            f"Objective: {spec['objective']}\n"
            f"Visual style reference: {spec['style_hint']}\n"
            f"Content type: {ct_label}\n"
            f"Tone: {tone_label}\n\n"
            f"Post concept / text:\n{concept}\n\n"
            f"Generate the complete visual brief for this post."
        )

        # ── Try Claude first ──────────────────────────────────────────────────
        try:
            import anthropic
            claude = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
            resp = claude.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=1200,
                system=VISUAL_SYSTEM,
                messages=[{"role": "user", "content": user_msg}],
            )
            logger.info("[visual_agent] Brief generated via Claude")
            return resp.content[0].text.strip()
        except Exception as e:
            logger.warning(f"[visual_agent] Claude failed ({e}) — falling back to GPT-4o")

        # ── GPT-4o fallback ───────────────────────────────────────────────────
        client = self._get_openai()
        resp = client.chat.completions.create(
            model="gpt-4o",
            max_tokens=1200,
            messages=[
                {"role": "system", "content": VISUAL_SYSTEM},
                {"role": "user",   "content": user_msg},
            ],
        )
        logger.info("[visual_agent] Brief generated via GPT-4o fallback")
        return resp.choices[0].message.content.strip()

    # ── Extract DALL·E prompt from brief ──────────────────────────────────────

    def _extract_image_prompt(self, brief: str) -> str:
        """Pull the ETAPA 2 block from the brief and clean it up."""
        # Try to extract between ETAPA 2 and ETAPA 3 headers
        match = re.search(
            r"##\s*ETAPA\s*2[^\n]*\n(.*?)(?=##\s*ETAPA\s*3|\Z)",
            brief,
            re.DOTALL | re.IGNORECASE,
        )
        if match:
            prompt = match.group(1).strip()
            # Remove any markdown formatting artifacts
            prompt = re.sub(r"\*\*.*?\*\*\n?", "", prompt)
            prompt = prompt.strip()
            return prompt

        # Fallback: return everything after the second "##" heading
        lines = brief.split("\n")
        collecting = False
        prompt_lines = []
        etapa_count = 0
        for line in lines:
            if line.strip().startswith("##"):
                etapa_count += 1
                if etapa_count == 2:
                    collecting = True
                    continue
                if etapa_count == 3:
                    break
            if collecting:
                prompt_lines.append(line)

        return "\n".join(prompt_lines).strip()

    # ── DALL·E 3 image generation ─────────────────────────────────────────────

    def _generate_image(self, prompt: str, size: str, platform: str) -> str:
        """
        Call OpenAI DALL·E 3 and save the result to outputs/images/.
        Filename format: <platform>-YYYYMMDD-HHMMSS.png
        Returns the local file path.
        """
        from datetime import datetime
        client = self._get_openai()

        # DALL·E 3 valid sizes: 1024x1024, 1792x1024, 1024x1792
        size_map = {
            "1792x1024": "1792x1024",   # X horizontal
            "1024x1024": "1024x1024",   # LinkedIn / Instagram square
            "1024x1792": "1024x1792",   # Instagram vertical (portrait)
        }
        dalle_size = size_map.get(size, "1024x1024")

        logger.info(f"[visual_agent] Generating image — platform={platform}, size={dalle_size}")

        response = client.images.generate(
            model="dall-e-3",
            prompt=prompt,
            size=dalle_size,
            quality="hd",
            n=1,
        )

        image_url = response.data[0].url

        # Download and save to outputs/images/ with timestamped name
        images_dir = Path("outputs/images")
        images_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        filename  = f"{platform}-{timestamp}.png"
        out_path  = images_dir / filename

        img_bytes = httpx.get(image_url, timeout=60).content
        out_path.write_bytes(img_bytes)

        logger.info(f"[visual_agent] Image saved → {out_path}")
        return str(out_path)

    # ── Fast path for agent-to-agent calls ───────────────────────────────────

    def generate_for_x(self, concept: str, content_type: str = "thought_leadership") -> str:
        """
        Convenience method called directly by x_agent (no BaseAgent envelope).
        Generates a 16:9 X banner image and returns the local file path.
        Raises on failure — caller handles errors.
        """
        spec  = PLATFORM_SPECS["x"]
        tone  = self._infer_tone(content_type)
        brief = self._build_creative_brief(
            platform     = "x",
            spec         = spec,
            content_type = content_type,
            concept      = concept,
            tone         = tone,
        )
        image_prompt = self._extract_image_prompt(brief)
        if not image_prompt:
            raise ValueError("Could not extract image prompt from brief")
        return self._generate_image(image_prompt, spec["dalle_size"], "x")

    # ── Tone inference ────────────────────────────────────────────────────────

    def _infer_tone(self, content_type: str) -> str:
        mapping = {
            "educativo":          "educativo",
            "institucional":      "corporativo",
            "autoridade":         "inspirador",
            "carrossel":          "educativo",
            "cta":                "inspirador",
            "thought_leadership": "visionario",
        }
        return mapping.get(content_type, "inspirador")
