"""
brand_image_agent — Agente especializado em geração de imagens com identidade de marca.

Responsabilidades:
  1. Recebe conceito + contexto de marca + plataforma destino
  2. Claude atua como diretor criativo: analisa, monta prompt otimizado por provedor
  3. Gera imagem via DALL-E 3 (OpenAI), Gemini Imagen 3 (Google) ou Grok Aurora (xAI)
  4. Injeta rodapé de marca (Pillow) com cores e texto da marca
  5. Envia preview para TELEGRAM_IMAGES_GROUP_ID
  6. Registra no Supabase (agents.brand_images)
  7. Retorna caminho da imagem para o agente solicitante

Ações disponíveis:
  generate     — Fluxo completo (uso padrão por outros agentes)
  prompt_only  — Retorna apenas o brief criativo + prompt (sem gerar imagem)
  history      — Lista últimas imagens geradas por marca/plataforma
  status       — Estatísticas de uso por provedor

Chamada de outros agentes:
  from agents.brand_image_agent.agent import BrandImageAgent
  agent = BrandImageAgent()
  result = agent.run({
      "action":       "generate",
      "brand":        "marlyson",           # marlyson | transfero | changing_lives | lumi
      "platform":     "linkedin",           # x | linkedin | instagram
      "concept":      "texto do post ou ideia central",
      "content_type": "thought_leadership", # editorial | photorealistic | vibrant | ...
      "provider":     "auto",               # auto | dalle3 | gemini | grok
  })
"""

import logging
import os
import time
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)

from agents.base_agent import BaseAgent
from agents.brand_image_agent.brands import (
    get_brand, get_platform, color_scheme_description, BRANDS, PLATFORM_SPECS,
)
from agents.brand_image_agent.providers import (
    generate_with_fallback, select_provider,
)

logger = logging.getLogger(__name__)

# ── Identidade ────────────────────────────────────────────────────────────────

MARLYSON_CONTEXT = (
    "Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm "
    "crypto/fintech, Crypto Valley Switzerland). Creator of BRZ, the first regulated "
    "stablecoin of Brazil. Co-founder of Changing Lives Institute and Projeto Lumi. "
    "Grew up in Nova Iguaçu, Baixada Fluminense, Rio de Janeiro."
)

# ── Sistema de direção criativa ───────────────────────────────────────────────

CREATIVE_DIRECTOR_SYSTEM = f"""\
You are a world-class creative director and AI image prompt engineer.
Your client: {MARLYSON_CONTEXT}

Your mission: take a social media post concept + brand guidelines + platform specs
and produce the perfect image generation prompt for the specified AI provider.

PROVIDER QUIRKS — tailor the prompt accordingly:

DALL-E 3:
  - Responds to: detailed scene descriptions, lighting, mood, composition rules
  - Strong at: editorial, minimalist, infographic-style, symbolic/metaphorical visuals
  - Format: detailed prose paragraph, no negative prompts
  - Max length: 3-4 sentences, highly specific

GEMINI IMAGEN 3:
  - Responds to: style references, mood words, color descriptions, texture
  - Strong at: photorealistic people, warm/vibrant scenes, documentary-style
  - Format: descriptive paragraph + style tags at the end
  - Max length: 2-3 sentences + 5-8 style tags

GROK AURORA:
  - Responds to: artistic direction, abstract concepts, bold aesthetic statements
  - Strong at: surreal compositions, bold graphic art, unconventional perspectives
  - Format: artistic brief with mood + aesthetic + reference style
  - Max length: 2-3 sentences with strong aesthetic direction

OUTPUT FORMAT — return exactly this JSON:
{{
  "creative_brief": "2-3 sentence description of the visual concept",
  "image_prompt": "the full optimised prompt for the specified provider",
  "mood": "one word: editorial | vibrant | warm | bold | minimal | dramatic",
  "key_visual_element": "the single most important visual element in this image",
  "text_overlay": "short text to overlay on image, or empty string if none needed"
}}

CRITICAL RULES:
- Never mention brand names, company names or personal names in the image prompt
  (AI image generators may refuse or distort them)
- Translate brand identity into colors, mood, composition — not explicit names
- Images must look native to the platform (X=wide editorial, LinkedIn=square premium, IG=vertical scroll-stopper)
- No stock photo look — always feel original, editorial, and premium
- Never include text or typography in the prompt unless specifically requested
"""


class BrandImageAgent(BaseAgent):

    NAME        = "brand_image_agent"
    DESCRIPTION = (
        "Specialized brand image generation agent. Generates platform-optimised images "
        "with brand identity (Márlyson, Transfero, Changing Lives, Lumi) using DALL-E 3, "
        "Gemini Imagen 3, and Grok Aurora. Sends preview to Telegram before returning."
    )
    VERSION     = "1.0.0"
    TOOLS       = []
    TRIGGER     = "manual"

    def __init__(self, config: dict = {}):
        super().__init__(config)
        self.bot_token    = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.preview_chat = os.environ.get("TELEGRAM_IMAGES_GROUP_ID", "")

    # ── Entry point ───────────────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "generate")

        if action == "generate":
            self.validate_payload(payload, ["brand", "platform", "concept"])
            return self._generate(payload)

        if action == "prompt_only":
            self.validate_payload(payload, ["brand", "platform", "concept"])
            return self._prompt_only(payload)

        if action == "history":
            return self._history(payload)

        if action == "status":
            return self._status()

        raise ValueError(f"Unknown action: '{action}'")

    # ── Fluxo principal de geração ────────────────────────────────────────────

    def _generate(self, payload: dict) -> dict:
        brand_key    = payload.get("brand", "marlyson").lower()
        platform_key = payload.get("platform", "instagram").lower()
        concept      = payload.get("concept", "")
        content_type = payload.get("content_type", "thought_leadership")
        provider_req = payload.get("provider", "auto").lower()

        brand    = get_brand(brand_key)
        platform = get_platform(platform_key)

        # ── 1. Claude como diretor criativo ──────────────────────────────────
        creative = self._get_creative_direction(
            concept      = concept,
            brand        = brand,
            platform     = platform,
            content_type = content_type,
            provider_req = provider_req,
        )

        image_prompt  = creative.get("image_prompt", concept)
        creative_brief = creative.get("creative_brief", "")
        text_overlay   = creative.get("text_overlay", "")

        # ── 2. Selecionar provedor ────────────────────────────────────────────
        if provider_req == "auto":
            style_kws = brand.get("style_keywords", []) + [content_type]
            provider  = select_provider(style_kws, content_type)
        else:
            provider = provider_req

        logger.info(
            f"[brand_image] Generating | brand={brand_key} | platform={platform_key} "
            f"| provider={provider} | content_type={content_type}"
        )

        # ── 3. Gerar imagem ───────────────────────────────────────────────────
        img_bytes, provider_used = generate_with_fallback(
            prompt        = image_prompt,
            provider      = provider,
            dalle_size    = platform.get("dalle_size", "1024x1024"),
            gemini_aspect = platform.get("gemini_aspect", "SQUARE"),
        )

        # ── 4. Injetar rodapé de marca ────────────────────────────────────────
        img_with_footer = self._add_brand_footer(
            img_bytes    = img_bytes,
            brand        = brand,
            platform_key = platform_key,
            text_overlay = text_overlay,
        )

        # ── 5. Salvar arquivo ─────────────────────────────────────────────────
        Path("outputs").mkdir(exist_ok=True)
        filename = (
            f"brand_{brand_key}_{platform_key}_{provider_used}_"
            f"{int(time.time())}.png"
        )
        file_path = Path("outputs") / filename
        file_path.write_bytes(img_with_footer)
        logger.info(f"[brand_image] Saved: {file_path}")

        # ── 6. Log no Supabase ────────────────────────────────────────────────
        self._log_to_supabase(
            brand_key    = brand_key,
            platform_key = platform_key,
            provider     = provider_used,
            prompt       = image_prompt,
            brief        = creative_brief,
            file_name    = filename,
            file_path    = str(file_path),
            content_type = content_type,
        )

        # ── 7. Preview no Telegram ────────────────────────────────────────────
        self._send_telegram_preview(
            file_path     = str(file_path),
            brand         = brand,
            platform      = platform,
            platform_key  = platform_key,
            provider_used = provider_used,
            creative_brief = creative_brief,
            concept       = concept,
        )

        return {
            "image_path":     str(file_path),
            "file_name":      filename,
            "provider":       provider_used,
            "brand":          brand_key,
            "platform":       platform_key,
            "creative_brief": creative_brief,
            "image_prompt":   image_prompt,
            "size":           platform.get("dalle_size", "1024x1024"),
        }

    # ── Prompt only (sem gerar imagem) ────────────────────────────────────────

    def _prompt_only(self, payload: dict) -> dict:
        brand_key    = payload.get("brand", "marlyson").lower()
        platform_key = payload.get("platform", "instagram").lower()
        concept      = payload.get("concept", "")
        content_type = payload.get("content_type", "thought_leadership")
        provider_req = payload.get("provider", "auto").lower()

        brand    = get_brand(brand_key)
        platform = get_platform(platform_key)

        if provider_req == "auto":
            provider = select_provider(
                brand.get("style_keywords", []) + [content_type],
                content_type,
            )
        else:
            provider = provider_req

        creative = self._get_creative_direction(
            concept      = concept,
            brand        = brand,
            platform     = platform,
            content_type = content_type,
            provider_req = provider,
        )
        creative["selected_provider"] = provider
        return creative

    # ── Direção criativa via Claude ───────────────────────────────────────────

    def _get_creative_direction(
        self,
        concept:      str,
        brand:        dict,
        platform:     dict,
        content_type: str,
        provider_req: str,
    ) -> dict:
        import anthropic, json as _json

        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

        brand_desc = (
            f"Brand: {brand.get('display_name')} — {brand.get('tagline')}\n"
            f"Style: {', '.join(brand.get('style_keywords', []))}\n"
            f"Tone: {brand.get('photographic_tone', '')}\n"
            f"{color_scheme_description(brand)}\n"
            f"Context: {brand.get('context_note', '')}\n"
            f"Avoid: {', '.join(brand.get('avoid', []))}"
        )

        platform_desc = (
            f"Platform: {platform.get('label')}\n"
            f"Format: {platform.get('ratio')} — {platform.get('style_hint')}\n"
            f"Text rule: {platform.get('max_text')}\n"
            f"Note: {platform.get('resolution_note', '')}"
        )

        user_msg = (
            f"POST CONCEPT:\n{concept}\n\n"
            f"BRAND GUIDELINES:\n{brand_desc}\n\n"
            f"PLATFORM SPECS:\n{platform_desc}\n\n"
            f"CONTENT TYPE: {content_type}\n"
            f"IMAGE PROVIDER: {provider_req}\n\n"
            f"Generate the creative brief and optimised image prompt."
        )

        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 1500,
                system     = CREATIVE_DIRECTOR_SYSTEM,
                messages   = [{"role": "user", "content": user_msg}],
            )
            raw = resp.content[0].text.strip()
            if raw.startswith("```"):
                raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = "\n".join(raw.split("\n")[:-1])
            return _json.loads(raw)
        except Exception as e:
            logger.warning(f"[brand_image] Creative direction failed: {e} — using concept as prompt")
            return {
                "creative_brief":     concept[:200],
                "image_prompt":       concept,
                "mood":               "editorial",
                "key_visual_element": concept[:80],
                "text_overlay":       "",
            }

    # ── Rodapé de marca com Pillow ────────────────────────────────────────────

    def _add_brand_footer(
        self,
        img_bytes:    bytes,
        brand:        dict,
        platform_key: str,
        text_overlay: str = "",
    ) -> bytes:
        """
        Adiciona rodapé com cor e texto da marca na parte inferior da imagem.
        Opcionalmente injeta text_overlay como headline centralizado.
        """
        try:
            from PIL import Image, ImageDraw, ImageFont
            from io import BytesIO

            img = Image.open(BytesIO(img_bytes)).convert("RGBA")
            w, h = img.size

            # ── Rodapé ────────────────────────────────────────────────────────
            footer_h     = max(36, int(h * 0.055))     # ~5.5% da altura
            footer_color = self._hex_to_rgb(brand.get("footer_bg", "#1E2761"))
            text_color   = self._hex_to_rgb(brand.get("text_hex", "#FFFFFF"))
            footer_text  = brand.get("footer_text", "")

            draw = ImageDraw.Draw(img)

            # Fundo do rodapé
            draw.rectangle(
                [(0, h - footer_h), (w, h)],
                fill=footer_color + (230,),   # leve transparência
            )

            # Texto do rodapé
            font_size = max(14, int(footer_h * 0.45))
            try:
                font_candidates = [
                    "/System/Library/Fonts/Supplemental/Arial.ttf",
                    "/System/Library/Fonts/Helvetica.ttc",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                ]
                font_path = next((p for p in font_candidates if Path(p).exists()), None)
                font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
            except Exception:
                font = ImageFont.load_default()

            if footer_text:
                bbox = draw.textbbox((0, 0), footer_text, font=font)
                tw   = bbox[2] - bbox[0]
                tx   = (w - tw) // 2
                ty   = h - footer_h + (footer_h - (bbox[3] - bbox[1])) // 2
                draw.text((tx, ty), footer_text, fill=text_color + (255,), font=font)

            # ── Linha de acento (cor primária) no topo do rodapé ──────────────
            accent_color = self._hex_to_rgb(brand.get("primary_hex", ["#028090"])[1] if len(brand.get("primary_hex", [])) > 1 else "#028090")
            draw.rectangle(
                [(0, h - footer_h - 3), (w, h - footer_h)],
                fill=accent_color + (255,),
            )

            # ── Text overlay no corpo da imagem (se solicitado) ───────────────
            if text_overlay:
                overlay_font_size = max(24, int(h * 0.04))
                try:
                    bold_candidates = [
                        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                        "/System/Library/Fonts/Helvetica.ttc",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    ]
                    bold_path = next((p for p in bold_candidates if Path(p).exists()), None)
                    overlay_font = ImageFont.truetype(bold_path, overlay_font_size) if bold_path else font
                except Exception:
                    overlay_font = font

                # Sombra
                ov_bbox = draw.textbbox((0, 0), text_overlay, font=overlay_font)
                ov_w    = ov_bbox[2] - ov_bbox[0]
                ov_x    = (w - ov_w) // 2
                ov_y    = int(h * 0.08)
                draw.text((ov_x + 2, ov_y + 2), text_overlay, fill=(0, 0, 0, 160), font=overlay_font)
                draw.text((ov_x, ov_y), text_overlay, fill=text_color + (255,), font=overlay_font)

            # ── Salvar como PNG ───────────────────────────────────────────────
            out = BytesIO()
            img.convert("RGB").save(out, format="PNG", optimize=True)
            return out.getvalue()

        except Exception as e:
            logger.warning(f"[brand_image] Footer injection failed (non-fatal): {e}")
            return img_bytes   # retorna imagem original sem rodapé

    def _hex_to_rgb(self, hex_color: str) -> tuple:
        h = hex_color.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

    # ── Preview Telegram ──────────────────────────────────────────────────────

    def _send_telegram_preview(
        self,
        file_path:     str,
        brand:         dict,
        platform:      dict,
        platform_key:  str,
        provider_used: str,
        creative_brief: str,
        concept:       str,
    ) -> None:
        """Envia preview da imagem gerada para o grupo TELEGRAM_IMAGES_GROUP_ID."""
        if not self.preview_chat or not self.bot_token:
            logger.warning("[brand_image] TELEGRAM_IMAGES_GROUP_ID não configurado — preview ignorado")
            return

        provider_icons = {"dalle3": "🎨", "gemini": "🌟", "grok": "⚡"}
        platform_icons = {"x": "🐦", "linkedin": "💼", "instagram": "📸"}

        caption = (
            f"{provider_icons.get(provider_used, '🖼')} *Imagem Gerada — {brand.get('display_name')}*\n"
            f"*Plataforma:* {platform_icons.get(platform_key, '📌')} {platform.get('label')}\n"
            f"*Provedor:* {provider_used.upper()}\n"
            f"*Formato:* {platform.get('ratio')}\n\n"
            f"*Brief criativo:*\n_{creative_brief[:400]}_\n\n"
            f"*Conceito original:*\n`{concept[:200]}`"
        )

        base = f"https://api.telegram.org/bot{self.bot_token}"
        try:
            with open(file_path, "rb") as img:
                r = httpx.post(
                    f"{base}/sendPhoto",
                    data={
                        "chat_id":    self.preview_chat,
                        "caption":    caption[:1024],
                        "parse_mode": "Markdown",
                    },
                    files={"photo": img},
                    timeout=30,
                )
            r.raise_for_status()
            logger.info(f"[brand_image] Preview enviado para grupo de imagens")
        except Exception as e:
            logger.warning(f"[brand_image] Falha ao enviar preview Telegram: {e}")

    # ── Log Supabase ──────────────────────────────────────────────────────────

    def _log_to_supabase(
        self,
        brand_key:    str,
        platform_key: str,
        provider:     str,
        prompt:       str,
        brief:        str,
        file_name:    str,
        file_path:    str,
        content_type: str,
    ) -> None:
        """Registra imagem gerada no Supabase via db.py."""
        try:
            import sys as _sys
            _sys.path.insert(0, str(Path(__file__).parent.parent.parent))
            from db import save_brand_image
            save_brand_image(
                brand        = brand_key,
                platform     = platform_key,
                provider     = provider,
                prompt       = prompt,
                brief        = brief,
                file_name    = file_name,
                file_path    = file_path,
                content_type = content_type,
            )
        except Exception as e:
            logger.warning(f"[brand_image] Supabase log failed (non-fatal): {e}")

    # ── Histórico ─────────────────────────────────────────────────────────────

    def _history(self, payload: dict) -> str:
        brand    = payload.get("brand", "")
        platform = payload.get("platform", "")
        limit    = int(payload.get("limit", 10))

        try:
            import sys as _sys
            _sys.path.insert(0, str(Path(__file__).parent.parent.parent))
            from db import get_brand_images
            images = get_brand_images(brand=brand, platform=platform, limit=limit)
        except Exception as e:
            return f"⚠️ Não foi possível recuperar histórico: {e}"

        if not images:
            return "Nenhuma imagem registrada ainda."

        lines = [f"🖼 *Últimas {len(images)} imagens geradas*\n"]
        for img in images:
            lines.append(
                f"• `{img.get('file_name', '?')}` — "
                f"{img.get('brand','?')} | {img.get('platform','?')} | "
                f"{img.get('provider','?')} | {str(img.get('created_at',''))[:10]}"
            )
        return "\n".join(lines)

    # ── Status ────────────────────────────────────────────────────────────────

    def _status(self) -> str:
        providers = ["DALL-E 3 (OpenAI)", "Gemini Imagen 3 (Google)", "Grok Aurora (xAI)"]
        keys_ok = {
            "OpenAI":  "✅" if os.environ.get("OPENAI_API_KEY") else "❌",
            "Gemini":  "✅" if os.environ.get("GEMINI_API_KEY") else "❌ (adicionar GEMINI_API_KEY ao .env)",
            "xAI/Grok":"✅" if os.environ.get("XAI_API_KEY") else "❌ (adicionar XAI_API_KEY ao .env)",
        }
        brands_list   = ", ".join(BRANDS.keys())
        platform_list = ", ".join(PLATFORM_SPECS.keys())

        return (
            f"🖼 *Brand Image Agent — Status*\n\n"
            f"*Provedores:*\n"
            + "\n".join(f"  {p}: {s}" for p, s in keys_ok.items()) +
            f"\n\n*Marcas configuradas:* {brands_list}\n"
            f"*Plataformas:* {platform_list}\n"
            f"*Preview Telegram:* {'✅ ' + self.preview_chat if self.preview_chat else '❌ TELEGRAM_IMAGES_GROUP_ID não configurado'}\n\n"
            f"_Roteamento automático: DALL-E 3 → editorial/corporate | Gemini → people/vibrant | Grok → artistic/bold_"
        )
