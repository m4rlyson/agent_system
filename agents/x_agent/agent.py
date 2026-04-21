"""
x_agent — X/Twitter content calendar and posting agent for Márlyson Silva.

Voice & Positioning: O Arquiteto da Infraestrutura Financeira Global

Handles:
  - Strategic content calendar (SQLite): scheduled posts across 4 pillars
  - DALL-E 3 image generation per post
  - Bilingual posting (EN root + PT-BR thread reply) via Twitter API
  - Telegram approval flow before every post goes live

Research is handled exclusively by research_engine (not this agent).

On-demand actions via run({"action": ...}):
  "post_now"        — stage today's calendar post for Telegram approval
  "post_to_x"       — execute an approved post (called after approval button)
  "calendar"        — show the full content calendar summary
  "reset_calendar"  — reset all used flags (cycle starts over)
  "start"           — start the calendar posting scheduler
  "stop"            — stop the scheduler
"""

import os
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

from agents.base_agent import BaseAgent
from agents.x_agent.database import (
    ensure_schema,
    seed_calendar,
    CALENDAR_POSTS,
    get_post_for_today,
    get_post_by_id,
    mark_post_used,
    mark_post_posted_to_x,
    record_x_post,
    get_calendar_summary,
    reset_used_flags,
)
from agents.x_agent.twitter_client import TwitterClient, TwitterClientError
from agents.visual_agent.agent import VisualAgent

logger = logging.getLogger(__name__)

SCAN_INTERVAL_SEC = 60 * 60

# ── Calendário temático semanal fixo ─────────────────────────────────────────
# week_day: 0=Segunda ... 6=Domingo (Python weekday())

WEEKLY_THEMES = {
    0: {
        "theme":       "Próximo Nível",
        "description": "O que vem agora? O que você precisa saber sobre mercado, sistema financeiro e vida.",
        "pillar":      "future_vision",
        "tone":        "provocativo e visionário — abre a semana com uma pergunta ou dado que expande perspectiva",
    },
    1: {
        "theme":       "Inovação e Transformação do Mercado",
        "description": "Como a tecnologia e novos modelos estão redesenhando o sistema financeiro global.",
        "pillar":      "infrastructure",
        "tone":        "analítico e estratégico — cases concretos, dados de mercado, tendências emergentes",
    },
    2: {
        "theme":       "Regulatório — Aplicação e Impactos",
        "description": "O que muda com novas regulações? Como navegar o cenário regulatório de cripto e fintech.",
        "pillar":      "infrastructure",
        "tone":        "direto e educativo — traduz regulação complexa em impacto prático para o operador",
    },
    3: {
        "theme":       "Execução Prática",
        "description": "Como se aplica na prática? Lições do campo, erros, decisões, o que funciona de verdade.",
        "pillar":      "education",
        "tone":        "operacional e autêntico — fala de quem já implementou, não de quem teoriza",
    },
    4: {
        "theme":       "IA — Aplicações e Impactos",
        "description": "Como a inteligência artificial está transformando finanças, cripto, negócios e a sociedade.",
        "pillar":      "future_vision",
        "tone":        "curioso e estratégico — não é hype, é impacto real e o que os líderes estão fazendo",
    },
    5: {
        "theme":       "Motivacional Técnico",
        "description": "A mudança depende de todos nós. Construir o futuro financeiro exige mais do que capital — exige coragem.",
        "pillar":      "inclusion",
        "tone":        "inspirador mas concreto — não clichê motivacional, mas convicção de quem está na trincheira",
    },
    6: {
        "theme":       "Reflexão Profunda",
        "description": "Uma provocação para parar, pensar e questionar. Sobre trajetória, propósito e o que realmente importa.",
        "pillar":      "inclusion",
        "tone":        "reflexivo e humano — filosófico sem ser vago, pessoal sem ser íntimo demais",
    },
}

# ── Identity ──────────────────────────────────────────────────────────────────

MARLYSON_CONTEXT = """\
Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm \
crypto/fintech, Crypto Valley Switzerland, $5–10M/day volume). Grew up in Nova \
Iguaçu, Baixada Fluminense, Rio. His conviction: the next generation of financial \
infrastructure will be built by people who were never supposed to build it."""


DAILY_POST_SYSTEM = """\
You are the official X (Twitter) ghostwriter for Márlyson Silva.

{marlyson_context}

TODAY'S THEME: {theme}
THEME DESCRIPTION: {description}
TONE GUIDE: {tone}

RULES:
- English post: 3–5 lines max. Strong opener (insight or data point, never a question).
  Line 1: hook — counterintuitive fact, bold claim, or specific number
  Line 2: context or explanation
  Line 3: strategic conviction close
  No hashtags (max 2 if essential: #BRZ #Stablecoins). No emojis (max 1).

- PT-BR post: translation + tonal adaptation for Brazilian audience.
  Same structure. More direct. Less formal.

- Both posts must feel written by a practitioner, not a commentator.
- One idea per post. No multi-topic sprawl.

CONTEXT FROM INTELLIGENCE (use as inspiration, not as the topic itself):
{context}

Return EXACTLY this format (nothing else):
EN:
[English post — 3 to 5 lines]

PT-BR:
[Portuguese post — 3 to 5 lines]

IMAGE_PROMPT:
[One sentence describing the ideal visual for this post — specific style, mood, composition for DALL-E]
"""


class TelegramNotifier:
    def __init__(self):
        self.token   = os.environ["TELEGRAM_BOT_TOKEN"]
        self.chat_id = os.environ.get("TELEGRAM_X_GROUP_ID", "")
        self.base    = f"https://api.telegram.org/bot{self.token}"

    def send(self, text: str) -> bool:
        if not self.chat_id:
            logger.warning("TELEGRAM_X_GROUP_ID not set — skipping notify")
            return False
        try:
            r = httpx.post(f"{self.base}/sendMessage", json={
                "chat_id":    self.chat_id,
                "text":       text[:4096],
                "parse_mode": "Markdown",
            }, timeout=15)
            r.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False

    def send_document(self, file_path: str, caption: str = "") -> bool:
        if not self.chat_id:
            return False
        try:
            with open(file_path, "rb") as f:
                r = httpx.post(f"{self.base}/sendDocument", data={
                    "chat_id":    self.chat_id,
                    "caption":    caption[:1024],
                    "parse_mode": "Markdown",
                }, files={"document": f}, timeout=30)
            r.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Telegram send_document failed: {e}")
            return False


class XAgent(BaseAgent):

    NAME        = "x_agent"
    DESCRIPTION = (
        "X/Twitter content calendar and posting agent. Manages the strategic content "
        "calendar (SQLite), generates DALL·E 3 images, and posts bilingual content "
        "(EN + PT-BR) via the Twitter API with Telegram approval flow."
    )
    VERSION     = "3.0.0"
    TOOLS       = ["create_pdf"]
    TRIGGER     = "scheduler"

    def __init__(self, config: dict = {}):
        super().__init__(config)
        self.notifier = TelegramNotifier()
        self.twitter  = TwitterClient()   # lazy init — safe even without .env credentials
        self.visual   = VisualAgent()     # lazy — generates post images via DALL·E 3
        self._running = False
        # Bootstrap database + seed calendar
        ensure_schema()
        seed_calendar(CALENDAR_POSTS)

    # ── Supabase helpers (lazy import) ────────────────────────────────────────

    def _db_save(self, **kwargs) -> str:
        try:
            from db import save_x_post
            return save_x_post(**kwargs)
        except Exception as e:
            logger.warning(f"[x_agent] db save_x_post failed: {e}")
            return ""

    def _db_update(self, post_id: str, **fields) -> bool:
        try:
            from db import update_x_post
            return update_x_post(post_id, **fields)
        except Exception as e:
            logger.warning(f"[x_agent] db update_x_post failed: {e}")
            return False

    def _db_get_today(self):
        try:
            from db import get_x_post_today
            return get_x_post_today()
        except Exception as e:
            logger.warning(f"[x_agent] db get_x_post_today failed: {e}")
            return None

    def _db_get_suggestions(self, week_day: int) -> list:
        try:
            from db import get_x_suggestions
            return get_x_suggestions(week_day)
        except Exception as e:
            logger.warning(f"[x_agent] db get_x_suggestions failed: {e}")
            return []

    # ── Weekly theme helpers ──────────────────────────────────────────────────

    def _today_theme(self) -> dict:
        """Retorna o tema do dia atual da semana."""
        day = datetime.now(timezone.utc).weekday()
        return WEEKLY_THEMES[day]

    def _get_llm_client(self):
        import anthropic
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY não configurado.")
        return anthropic.Anthropic(api_key=key)

    # ── Gerar post diário baseado no tema do dia ──────────────────────────────

    def generate_daily_post(self, context: str = "") -> dict:
        """
        Pipeline principal do novo x_agent:
          1. Identifica tema do dia da semana
          2. Busca sugestão do research_engine no Supabase (se houver)
          3. Gera texto EN + PT-BR via Claude Sonnet
          4. Salva no Supabase com status='pending_text'
          5. Retorna dict com tudo para o Telegram enviar com botões

        context: contexto opcional (do research engine ou manual)
        """
        from datetime import date as _date
        today      = _date.today()
        week_day   = today.weekday()
        theme_cfg  = WEEKLY_THEMES[week_day]
        theme      = theme_cfg["theme"]

        logger.info(f"[x_agent] Gerando post diário — {theme} (weekday={week_day})")

        # Verificar se já existe post para hoje
        existing = self._db_get_today()
        if existing and existing["status"] not in ("suggestion",):
            logger.info(f"[x_agent] Post de hoje já existe (status={existing['status']})")
            return existing

        # Buscar sugestão do research engine
        if not context:
            suggestions = self._db_get_suggestions(week_day)
            if suggestions:
                context = suggestions[0].get("context", "")
                logger.info(f"[x_agent] Usando sugestão do research engine")

        # Gerar conteúdo via Claude Sonnet
        try:
            client = self._get_llm_client()
            prompt = DAILY_POST_SYSTEM.format(
                marlyson_context = MARLYSON_CONTEXT,
                theme            = theme,
                description      = theme_cfg["description"],
                tone             = theme_cfg["tone"],
                context          = context[:2000] if context else "Sem contexto específico — use seu conhecimento geral sobre o tema.",
            )
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 1000,
                messages   = [{"role": "user", "content": "Generate today's X post based on the theme and context provided."}],
                system     = prompt,
            )
            raw = resp.content[0].text.strip()
        except Exception as e:
            logger.error(f"[x_agent] Geração de conteúdo falhou: {e}")
            return {"error": str(e)}

        # Parsear resposta
        draft_en, draft_ptbr, image_prompt = self._parse_post_response(raw)

        # Salvar no Supabase
        post_id = self._db_save(
            week_day       = week_day,
            theme          = theme,
            scheduled_date = today.isoformat(),
            context        = context,
            draft_en       = draft_en,
            draft_ptbr     = draft_ptbr,
            image_prompt   = image_prompt,
            status         = "pending_text",
            created_by     = "x_agent",
        )

        result = {
            "post_id":      post_id,
            "week_day":     week_day,
            "theme":        theme,
            "description":  theme_cfg["description"],
            "draft_en":     draft_en,
            "draft_ptbr":   draft_ptbr,
            "image_prompt": image_prompt,
            "status":       "pending_text",
            "scheduled_date": today.isoformat(),
        }
        logger.info(f"[x_agent] Post gerado e salvo — id={post_id}")
        return result

    def _parse_post_response(self, raw: str) -> tuple:
        """Extrai EN, PT-BR e IMAGE_PROMPT do texto gerado pelo Claude."""
        draft_en      = ""
        draft_ptbr    = ""
        image_prompt  = ""

        lines   = raw.split("\n")
        section = None

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("EN:"):
                section = "en"
                rest = stripped[3:].strip()
                if rest:
                    draft_en = rest
            elif stripped.startswith("PT-BR:"):
                section = "ptbr"
                rest = stripped[6:].strip()
                if rest:
                    draft_ptbr = rest
            elif stripped.startswith("IMAGE_PROMPT:"):
                section = "image"
                rest = stripped[13:].strip()
                if rest:
                    image_prompt = rest
            elif stripped == "---":
                section = None
            elif section == "en" and stripped:
                draft_en += ("\n" if draft_en else "") + stripped
            elif section == "ptbr" and stripped:
                draft_ptbr += ("\n" if draft_ptbr else "") + stripped
            elif section == "image" and stripped:
                image_prompt += (" " if image_prompt else "") + stripped

        return draft_en.strip(), draft_ptbr.strip(), image_prompt.strip()

    def generate_image_for_post(self, post_id: str, image_prompt: str, theme: str) -> Optional[str]:
        """
        Gera imagem para o post via brand_image_agent.
        Atualiza o registro no Supabase com o caminho da imagem.
        Retorna o caminho do arquivo ou None se falhar.
        """
        try:
            from agents.brand_image_agent.agent import BrandImageAgent
            bia = BrandImageAgent()
            result = bia.run({
                "action":   "generate",
                "brand":    "marlyson",
                "platform": "x",
                "brief":    f"{theme}: {image_prompt}",
                "style":    "editorial",
            })
            if result["status"] == "success" and result.get("payload"):
                payload   = result["payload"]
                file_path = payload.get("file_path", "")
                if file_path and post_id:
                    self._db_update(post_id,
                        image_path     = file_path,
                        status         = "pending_image",
                    )
                return file_path
        except Exception as e:
            logger.warning(f"[x_agent] Geração de imagem falhou: {e}")
        return None

    def rewrite_post(self, post_id: str, instructions: str) -> dict:
        """
        Reescreve um post baseado no feedback do usuário.
        Atualiza o Supabase e retorna o novo conteúdo.
        """
        # Buscar post atual
        try:
            from db import db as _db
            resp = _db().schema("x_agent").table("posts").select("*").eq("id", post_id).limit(1).execute()
            post = resp.data[0] if resp.data else None
        except Exception:
            post = None

        if not post:
            return {"error": "Post não encontrado"}

        theme_cfg = WEEKLY_THEMES.get(post.get("week_day", 0), WEEKLY_THEMES[0])
        context   = post.get("context", "")
        prev_en   = post.get("draft_en", "")

        try:
            client = self._get_llm_client()
            system = DAILY_POST_SYSTEM.format(
                marlyson_context = MARLYSON_CONTEXT,
                theme            = post.get("theme", theme_cfg["theme"]),
                description      = theme_cfg["description"],
                tone             = theme_cfg["tone"],
                context          = context[:2000] if context else "Sem contexto.",
            )
            rewrite_prompt = (
                f"Previous version:\n{prev_en}\n\n"
                f"User feedback: {instructions}\n\n"
                f"Rewrite the post incorporating this feedback. Keep the same format."
            )
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 1000,
                system     = system,
                messages   = [{"role": "user", "content": rewrite_prompt}],
            )
            raw = resp.content[0].text.strip()
        except Exception as e:
            return {"error": str(e)}

        draft_en, draft_ptbr, image_prompt = self._parse_post_response(raw)

        self._db_update(post_id,
            draft_en             = draft_en,
            draft_ptbr           = draft_ptbr,
            image_prompt         = image_prompt,
            status               = "pending_text",
            rewrite_instructions = instructions,
            image_path           = None,
        )

        return {
            "post_id":      post_id,
            "week_day":     post.get("week_day"),
            "theme":        post.get("theme"),
            "draft_en":     draft_en,
            "draft_ptbr":   draft_ptbr,
            "image_prompt": image_prompt,
            "status":       "pending_text",
            "scheduled_date": post.get("scheduled_date"),
        }

    # ── BaseAgent entry point ─────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "post_now")

        # ── Novo pipeline Supabase ────────────────────────────────────────────
        if action == "generate_daily":
            context = payload.get("context", "")
            return self.generate_daily_post(context=context)

        if action == "rewrite":
            post_id      = payload.get("post_id", "")
            instructions = payload.get("instructions", "")
            return self.rewrite_post(post_id, instructions)

        if action == "generate_image":
            post_id      = payload.get("post_id", "")
            image_prompt = payload.get("image_prompt", "")
            theme        = payload.get("theme", "")
            return self.generate_image_for_post(post_id, image_prompt, theme)

        if action == "today_theme":
            return self._today_theme()

        # ── Pipeline legado (SQLite calendar) ────────────────────────────────
        if action == "post_now":
            return self._stage_calendar_post(triggered_by="on-demand", staging_mode=True)

        if action == "post_to_x":
            return self._post_to_x(payload)

        if action == "calendar":
            return get_calendar_summary()

        if action == "reset_calendar":
            reset_used_flags()
            return "✅ Content calendar reset — all posts marked as unused."

        if action == "start":
            self.start_scheduler()
            return "✅ X calendar scheduler started"

        if action == "stop":
            self.stop_scheduler()
            return "✅ X calendar scheduler stopped"

        raise ValueError(f"Unknown action: {action}")

    # ── Calendar posting cycle ────────────────────────────────────────────────
    # NOTE: Research is handled by research_engine, not this agent.

    def _stage_calendar_post(
        self,
        triggered_by: str = "fallback",
        cycle_info: str = "",
        staging_mode: bool = False,
    ) -> Any:
        """
        Prepare today's scheduled calendar post.

        staging_mode=False (default):
            Sends post text directly to Telegram (scheduler fallback path).
            Marks post as used. Returns a result string.

        staging_mode=True (approval flow):
            Returns a structured dict for agent_telegram.py to wrap with
            approval buttons. Does NOT mark post as used yet.
        """
        post = get_post_for_today()
        if not post:
            msg = "⚠️ Content calendar is empty. Run reset or seed to repopulate."
            if not staging_mode:
                self.notifier.send(msg)
            return {"error": msg} if staging_mode else msg

        today = datetime.now(timezone.utc).strftime("%A, %d %B %Y")

        pillar_label = {
            "macro":         "Global Macro",
            "education":     "Market Education",
            "behind_scenes": "Behind the Scenes",
            "conviction":    "Conviction",
            "future":        "Future Vision",
            "thread":        "Weekly Thread",
        }.get(post["pillar"], post["pillar"].title())

        if staging_mode:
            # Generate image for the post before sending for approval
            image_path = None
            try:
                logger.info("[x_agent] Generating image for post…")
                content_type = {
                    "macro":         "thought_leadership",
                    "education":     "educativo",
                    "behind_scenes": "autoridade",
                    "conviction":    "thought_leadership",
                    "future":        "thought_leadership",
                    "thread":        "thought_leadership",
                }.get(post["pillar"], "thought_leadership")
                image_path = self.visual.generate_for_x(
                    concept      = post["content_en"],
                    content_type = content_type,
                )
                logger.info(f"[x_agent] Image generated → {image_path}")
            except Exception as e:
                logger.warning(f"[x_agent] Image generation failed (will post text-only): {e}")

            # Return structured data — Telegram layer handles approval buttons
            return {
                "post_id":      post["id"],
                "pillar":       post["pillar"],
                "pillar_label": pillar_label,
                "theme":        post["theme"],
                "week":         post["week"],
                "day_of_week":  post["day_of_week"],
                "content_en":   post["content_en"],
                "content_pt":   post.get("content_pt") or "",
                "is_thread":    post["pillar"] == "thread",
                "image_path":   image_path,   # None if generation failed
            }

        # ── Direct Telegram send (scheduler fallback) ──────────────────────
        if triggered_by == "fallback":
            header = (
                f"*Scheduled Content — {today}*\n"
                f"_No market signal found this cycle. Serving strategic post._\n\n"
            )
        else:
            header = f"*X Post — {today}*\n\n"

        message = (
            f"{header}"
            f"*Pillar:* {pillar_label}  |  *Theme:* {post['theme']}\n\n"
            f"{post['content_en']}"
        )
        if post.get("content_pt"):
            message += f"\n\n---\n_{post['content_pt']}_"

        self.notifier.send(message)
        mark_post_used(post["id"])

        result = (
            f"Calendar post sent — Week {post['week']}, {post['day_of_week']} "
            f"({pillar_label}): {post['theme']}"
        )
        logger.info(f"[x_agent] {result}")
        return result

    # ── Post to X (called after Telegram approval) ────────────────────────────

    def _post_to_x(self, payload: dict) -> str:
        """
        Action handler: post an approved post to X.

        Payload keys:
          post_id (int | None)  — content_calendar.id (None for research posts)
          content (str)         — full post text
          pillar  (str)         — detects thread posts (pillar == "thread")
          source  (str)         — 'calendar' | 'research'
        """
        post_id    = payload.get("post_id")
        content    = payload.get("content", "").strip()
        content_pt = payload.get("content_pt", "").strip()
        pillar     = payload.get("pillar", "")
        source     = payload.get("source", "calendar")
        image_path = payload.get("image_path")   # optional — None means text-only

        if not content:
            return "❌ No content provided for post_to_x."

        is_thread = (pillar == "thread")

        try:
            if is_thread:
                # Full thread (weekly thread pillar): post root with image,
                # remaining parts as plain text replies, PT-BR as final reply
                tweet_ids, summary = self._post_thread(
                    content    = content,
                    calendar_id= post_id,
                    source     = source,
                    pillar     = pillar,
                    image_path = image_path,
                    content_pt = content_pt,
                )
                root_id = tweet_ids[0] if tweet_ids else None
            else:
                # Standard bilingual post:
                #   Tweet 1 (root) — EN content + image
                #   Tweet 2 (reply) — PT-BR content (text only)
                if image_path:
                    result = self.twitter.post_tweet_with_media(content, image_path)
                else:
                    result = self.twitter.post_tweet(content)

                root_id = result.tweet_id
                record_x_post(
                    tweet_id    = result.tweet_id,
                    content     = content,
                    source      = source,
                    pillar      = pillar,
                    calendar_id = post_id,
                )

                # PT-BR as reply (thread tweet 2)
                if content_pt:
                    try:
                        pt_result = self.twitter.post_reply(content_pt, reply_to_id=root_id)
                        record_x_post(
                            tweet_id       = pt_result.tweet_id,
                            content        = content_pt,
                            source         = source,
                            pillar         = pillar,
                            calendar_id    = post_id,
                            is_thread_part = True,
                            thread_root_id = root_id,
                        )
                        summary = f"Tweet + PT-BR reply posted → root={root_id}"
                    except TwitterClientError as e:
                        logger.warning(f"[x_agent] PT-BR reply failed: {e}")
                        summary = f"Tweet posted (PT-BR reply failed) → {root_id}"
                else:
                    summary = f"Tweet posted → {root_id}"

        except TwitterClientError as e:
            logger.error(f"[x_agent] X API error: {e}")
            return f"❌ X API error: {e}"

        # Update calendar record
        if post_id is not None:
            mark_post_used(post_id)
            if root_id:
                mark_post_posted_to_x(post_id, root_id)

        logger.info(f"[x_agent] {summary}")
        return f"✅ {summary}"

    # ── Thread poster ─────────────────────────────────────────────────────────

    def _post_thread(
        self,
        content: str,
        calendar_id,
        source: str,
        pillar: str,
        image_path: str = None,
        content_pt: str = "",
    ):
        """
        Split thread content into parts and post as a native X reply chain.

        Thread format in content_en:
            Thread: Title\n\n1/ ...\n\n2/ ...\n\n3/ ...

        Root tweet gets the image (if provided).
        Remaining parts posted as plain text replies.
        PT-BR version (if provided) appended as the final reply.

        Returns: (list_of_tweet_ids, summary_string)
        """
        MAX_LEN = 280
        raw_parts = [p.strip() for p in content.split("\n\n") if p.strip()]
        parts = [
            p if len(p) <= MAX_LEN else p[: MAX_LEN - 1] + "…"
            for p in raw_parts
        ]

        if not parts:
            raise TwitterClientError("Thread produced zero parts after splitting.")

        results = []

        # Root tweet — with image if available
        if image_path:
            root = self.twitter.post_tweet_with_media(parts[0], image_path)
        else:
            root = self.twitter.post_tweet(parts[0])
        results.append(root)
        root_id = root.tweet_id

        # Remaining thread parts as plain text replies
        prev_id = root_id
        for part_text in parts[1:]:
            reply = self.twitter.post_reply(part_text, reply_to_id=prev_id)
            results.append(reply)
            prev_id = reply.tweet_id

        # PT-BR as final reply
        if content_pt and content_pt.strip():
            try:
                pt_result = self.twitter.post_reply(
                    content_pt.strip(), reply_to_id=prev_id
                )
                results.append(pt_result)
            except TwitterClientError as e:
                logger.warning(f"[x_agent] PT-BR thread reply failed: {e}")

        for idx, res in enumerate(results):
            record_x_post(
                tweet_id       = res.tweet_id,
                content        = res.text,
                source         = source,
                pillar         = pillar,
                calendar_id    = calendar_id,
                is_thread_part = (idx > 0),
                thread_root_id = root_id if idx > 0 else None,
            )

        summary = f"Thread posted → {len(results)} tweets, root={root_id}"
        return [r.tweet_id for r in results], summary

    # ── Scheduler — calendar posting only ────────────────────────────────────
    # Research is handled exclusively by research_engine.

    def start_scheduler(self):
        if self._running:
            return
        self._running = True
        self.notifier.send(
            f"*X Calendar Scheduler started*\n"
            f"  Posting every `{SCAN_INTERVAL_SEC // 60} min`\n"
            f"  Voice: O Arquiteto da Infraestrutura Financeira Global\n"
            f"  Source: Strategic content calendar (SQLite)"
        )
        t = threading.Thread(target=self._scheduler_loop, daemon=True)
        t.start()
        logger.info("XAgent calendar scheduler started")

    def stop_scheduler(self):
        self._running = False
        logger.info("XAgent calendar scheduler stopped")

    def _scheduler_loop(self):
        """
        Scheduler do X Agent — roda a cada hora.
        Às 8h BRT (11h UTC): gera o post do dia e envia para aprovação no Telegram.
        Outras horas: só verifica se há post pendente de aprovação.
        """
        import json

        while self._running:
            try:
                now_utc  = datetime.now(timezone.utc)
                hour_utc = now_utc.hour

                # Às 11h UTC (8h BRT) gera e envia post do dia para aprovação
                if hour_utc == 11:
                    existing = self._db_get_today()
                    if not existing or existing["status"] == "suggestion":
                        logger.info("[x_agent] Scheduler: gerando post diário para aprovação")
                        post_data = self.generate_daily_post()
                        if post_data and "draft_en" in post_data:
                            # Notifica via Telegram — agent_telegram gerencia os botões
                            self.notifier.send(
                                f"📝 *X — Post do Dia*\n"
                                f"_Tema: {post_data.get('theme','?')}_\n\n"
                                f"*EN:*\n{post_data.get('draft_en','')}\n\n"
                                f"*PT-BR:*\n{post_data.get('draft_ptbr','')}\n\n"
                                f"_Use /xpost para ver com botões de aprovação_"
                            )
            except Exception as e:
                logger.error(f"[x_agent] Scheduler error: {e}")
                self.notifier.send(f"⚠️ X agent scheduler error: {e}")
            time.sleep(SCAN_INTERVAL_SEC)
