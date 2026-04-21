"""
agent_telegram.py — Telegram entry point for the agentic workflow system.

Routes incoming messages to the correct specialist agent:
  - research_engine  → Unified thought-leadership intelligence + X deep monitor
  - x_agent          → Content calendar, image generation, Twitter posting
  - linkedin_agent   → On-demand LinkedIn post generation
  - instagram_agent  → On-demand Instagram content briefs
  - visual_agent     → DALL·E 3 HD image generation per platform
  - crypto_agent     → Trading · balances · reports · positions
  - news (inline)    → News summary via Claude/GPT
  - orchestrator     → Agent pipeline directives

Usage:
    python agent_telegram.py
"""

import os
import re
import time
import uuid
import logging
import threading
from datetime import datetime, timezone
from typing import Optional

from anthropic import Anthropic
from openai import OpenAI
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, MessageHandler, CommandHandler,
    CallbackQueryHandler, filters, ContextTypes,
)
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)

import sys
sys.path.insert(0, os.path.dirname(__file__))
from orchestrator import orchestrate, run_command
from agents.linkedin_agent.agent import LinkedinAgent
from agents.instagram_agent.agent import InstagramAgent
from agents.x_agent.agent import XAgent
from agents.crypto_agent.agent import CryptoAgent
from agents.visual_agent.agent import VisualAgent
from agents.research_engine.agent import ResearchEngine
from agents.brand_image_agent.agent import BrandImageAgent

anthropic_client = Anthropic()
openai_client    = OpenAI()

# Per-user conversation history (shared across all tasks for context continuity)
conversation_history: dict = {}

linkedin_agent  = LinkedinAgent()
instagram_agent = InstagramAgent()
x_agent         = XAgent()
crypto_agent    = CryptoAgent()
visual_agent      = VisualAgent()
research_engine   = ResearchEngine()
brand_image_agent = BrandImageAgent()

# ── X approval flow state ─────────────────────────────────────────────────────
# Keyed by short token (UUID hex). Value: dict with all data needed for post_to_x.
# Entries removed on approval or cancellation.
# In-memory only — staged posts do not survive a bot restart.
pending_posts: dict = {}

# ── X comment approval state ──────────────────────────────────────────────────
# Keyed by short token. Value: {"comment": str, "handle": str, "leader": str}
# User taps [💬 Comment] → copied to clipboard / shown for manual posting.
pending_comments: dict = {}

# ── Agenda approval state ─────────────────────────────────────────────────────
# Keyed by short token. Value: {"post_id": str, "platform": str, "draft_text": str, "image_path": str|None}
# Criado pelo scheduler diário — removido na aprovação ou rejeição.
pending_agenda: dict = {}

# ── Chat IDs dos grupos Telegram por plataforma ───────────────────────────────
AGENDA_CHAT_IDS = {
    "x":         os.getenv("TELEGRAM_X_GROUP_ID", ""),
    "linkedin":  os.getenv("TELEGRAM_LINKEDIN_GROUP_ID", ""),
    "instagram": os.getenv("TELEGRAM_INSTAGRAM_GROUP_ID", ""),
}

# ── Routing keywords ────────────────────────────────────────────────────────────

LINKEDIN_KEYWORDS = (
    "linkedin", "post linkedin", "escreve um post", "escribe un post",
    "linkedin research", "pesquisa linkedin", "linkedin scan",
)

INSTAGRAM_KEYWORDS = (
    "instagram", "insta", "reels", "stories", "post para o instagram",
    "instagram research", "pesquisa instagram", "instagram scan",
)

X_KEYWORDS = (
    "twitter", "x post", "tweet", "x research", "pesquisa x",
    "x scan", "x market", "x intelligence",
)

NEWS_KEYWORDS = (
    "news", "summary", "resumo", "resumen", "what's happening",
    "o que está acontecendo",
)

CRYPTO_KEYWORDS = (
    "crypto", "trade", "trading", "bitcoin", "btc", "eth", "binance",
    "poloniex", "arbitrage", "arb", "balances", "portfolio",
    "start trading", "stop trading", "daily report", "crypto status",
    "report", "resumo", "últimas operações", "últimas trades",
    "last operations", "last trades", "operações",
    "position", "positions", "posição", "posições", "cost basis",
    "avg cost", "custo médio", "p&l", "pnl", "take profit", "stop loss",
    "portfolio history", "equity curve", "patrimônio", "snapshot",
    # Token whitelist management
    "add token", "remove token", "adicionar token", "remover token",
    "token whitelist", "token list", "tradable tokens", "whitelist",
    "ada", "bch", "bnb", "doge", "mana", "sol", "uni",
)

RESEARCH_KEYWORDS = (
    "research engine", "intelligence", "thought leaders", "monitor",
    "monitoramento", "inteligência", "líderes de opinião",
    "research cycle", "ciclo de pesquisa",
)

VISUAL_KEYWORDS = (
    "visual", "imagem", "image", "gera imagem", "generate image",
    "create image", "cria imagem", "dall-e", "dalle", "visual content",
    "conteúdo visual", "arte", "design", "banner", "cover", "post image",
    "imagem para", "image for", "visual para", "visual for",
)

BRAND_IMAGE_KEYWORDS = (
    "brand image", "imagem de marca", "gera imagem de marca",
    "imagem para marca", "image for brand", "brand visual",
    "transfero image", "imagem transfero", "imagem marlyson",
    "changing lives image", "lumi image", "imagem lumi",
    "brand photo", "foto de marca", "visual de marca",
    "dalle3", "gemini image", "grok image", "image agent",
    "generate brand", "cria visual de marca",
)

ORCHESTRATOR_KEYWORDS = (
    "create agent", "cria agente", "update agent", "atualiza agente",
    "pipeline", "run pipeline", "list agents", "status agent",
    "orchestrate", "build agent", "disable agent", "rebuild agent",
    # variações em português
    "agentes ativos", "listar agentes", "quais agentes", "agentes cadastrados",
    "ver agentes", "mostrar agentes", "agentes disponíveis",
)

NEWS_SYSTEM_PROMPT = """You are a news analyst for Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm crypto/fintech).

For every news request:
- Return exactly 5 bullet points on the topic
- Each bullet: [Source] Date — one clear sentence
- End with a 2-line "So what?" takeaway relevant to Márlyson's context (LatAm crypto/fintech/BRZ/Transfero)

GENERAL RULES:
- Always reply in the same language the message was sent in
- Start every completed response with ✅
- Never use corporate filler phrases
"""


def _detect_route(text: str) -> str:
    lower = text.lower()
    if any(kw in lower for kw in ORCHESTRATOR_KEYWORDS):
        return "orchestrator"
    if any(kw in lower for kw in BRAND_IMAGE_KEYWORDS):
        return "brand_image"
    if any(kw in lower for kw in CRYPTO_KEYWORDS):
        return "crypto"
    if any(kw in lower for kw in RESEARCH_KEYWORDS):
        return "research"
    if any(kw in lower for kw in VISUAL_KEYWORDS):
        return "visual"
    if any(kw in lower for kw in X_KEYWORDS):
        return "x"
    if any(kw in lower for kw in LINKEDIN_KEYWORDS):
        return "linkedin"
    if any(kw in lower for kw in INSTAGRAM_KEYWORDS):
        return "instagram"
    if any(kw in lower for kw in NEWS_KEYWORDS):
        return "news"
    return "default"


# ── LLM call helpers ────────────────────────────────────────────────────────────

def _call_claude(system: str, history: list) -> Optional[str]:
    for attempt in range(3):
        try:
            resp = anthropic_client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=2000,
                system=system,
                messages=history,
            )
            return resp.content[0].text
        except Exception as e:
            error_str = str(e).lower()
            if "credit" in error_str or "billing" in error_str:
                raise Exception("billing")
            if "overloaded" in error_str and attempt < 2:
                wait = (attempt + 1) * 5
                logging.warning(f"Claude overloaded, attempt {attempt + 1}/3. Waiting {wait}s...")
                time.sleep(wait)
            else:
                logging.warning(f"Claude failed attempt {attempt + 1}/3: {e}")
    return None


def _call_gpt(system: str, history: list) -> Optional[str]:
    try:
        messages = [{"role": "system", "content": system}] + history
        resp = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            max_tokens=2000,
            messages=messages,
        )
        return resp.choices[0].message.content
    except Exception as e:
        logging.error(f"GPT fallback failed: {e}")
        return None


def _llm_with_fallback(system: str, history: list) -> tuple:
    """Returns (reply_text, model_used). Tries Claude first, then GPT."""
    reply = _call_claude(system, history)
    if reply:
        return reply, "claude"
    reply = _call_gpt(system, history)
    if reply:
        return reply, "gpt"
    return None, None


# ── X approval flow helpers (2-step: texto → imagem) ────────────────────────────
#
# Fluxo:
#   1. _send_x_text_approval()  → envia texto com 3 botões
#      ✅ Aprovar Texto  → auto-gera imagem → _send_x_image_approval()
#      ✏️ Reescrever    → pede feedback → regenera texto
#      ❌ Rejeitar      → marca como rejeitado
#
#   2. _send_x_image_approval() → envia imagem com 3 botões
#      ✅ Aprovar Imagem → marca approved → pronto para postar
#      🔄 Regenerar      → gera nova imagem
#      ❌ Cancelar       → descarta imagem (texto continua aprovado)
#
# pending_posts[token] = {
#   "post_id", "draft_en", "draft_ptbr", "image_prompt",
#   "theme", "stage" ("text"|"image"), "image_path"
# }

async def _send_x_text_approval(message, post_data: dict) -> None:
    """Envia o texto do post com botões de aprovação (etapa 1)."""
    token = uuid.uuid4().hex[:12]

    pending_posts[token] = {
        "post_id":      post_data.get("post_id", ""),
        "draft_en":     post_data.get("draft_en", post_data.get("content_en", "")),
        "draft_ptbr":   post_data.get("draft_ptbr", post_data.get("content_pt", "")),
        "image_prompt": post_data.get("image_prompt", ""),
        "theme":        post_data.get("theme", ""),
        "stage":        "text",
        "image_path":   None,
        # legado — mantido para compatibilidade com _post_to_x
        "content":      post_data.get("draft_en", post_data.get("content_en", "")),
        "content_pt":   post_data.get("draft_ptbr", post_data.get("content_pt", "")),
        "pillar":       post_data.get("pillar", ""),
        "source":       "supabase",
    }

    theme    = post_data.get("theme", "")
    draft_en = post_data.get("draft_en", post_data.get("content_en", ""))
    draft_pt = post_data.get("draft_ptbr", post_data.get("content_pt", ""))

    caption = (
        f"📝 *X Post — Aprovação de Texto*\n"
        f"_Tema: {theme}_\n\n"
        f"*EN:*\n{draft_en[:800]}\n\n"
        f"*PT-BR:*\n{draft_pt[:600]}"
    )

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Aprovar Texto",  callback_data=f"xt_approve:{token}"),
        InlineKeyboardButton("✏️ Reescrever",    callback_data=f"xt_rewrite:{token}"),
        InlineKeyboardButton("❌ Rejeitar",       callback_data=f"xt_reject:{token}"),
    ]])

    await message.reply_text(caption, parse_mode="Markdown", reply_markup=keyboard)


async def _send_x_image_approval(message, token: str, image_path: str) -> None:
    """Envia a imagem gerada com botões de aprovação (etapa 2)."""
    post_data  = pending_posts.get(token, {})
    theme      = post_data.get("theme", "")

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Aprovar Imagem", callback_data=f"xi_approve:{token}"),
        InlineKeyboardButton("🔄 Regenerar",      callback_data=f"xi_regen:{token}"),
        InlineKeyboardButton("❌ Cancelar",        callback_data=f"xi_cancel:{token}"),
    ]])

    caption = f"🖼 *X Post — Aprovação de Imagem*\n_Tema: {theme}_"

    if image_path:
        try:
            with open(image_path, "rb") as img:
                await message.reply_photo(
                    photo        = img,
                    caption      = caption,
                    parse_mode   = "Markdown",
                    reply_markup = keyboard,
                )
            return
        except Exception as e:
            logging.warning(f"[telegram] Falha ao enviar imagem: {e}")

    # Fallback: texto indicando que a imagem falhou
    await message.reply_text(
        f"{caption}\n\n⚠️ _Imagem não pôde ser carregada — clique 🔄 para tentar novamente_",
        parse_mode   = "Markdown",
        reply_markup = keyboard,
    )


async def _stage_x_post_for_approval(message, staged: dict) -> None:
    """
    Compat wrapper: converte o formato legado do _stage_calendar_post para o novo fluxo.
    Detecta automaticamente se é formato novo (draft_en) ou legado (content_en).
    """
    # Normaliza para formato novo
    if "content_en" in staged and "draft_en" not in staged:
        staged["draft_en"]   = staged["content_en"]
        staged["draft_ptbr"] = staged.get("content_pt", "")

    await _send_x_text_approval(message, staged)


# ── X monitor — send per-post cards with comment approval buttons ───────────────

async def _send_monitor_results(message, result: dict) -> None:
    """
    Send the x_monitor result as a series of Telegram messages — one per post.

    Posts with a suggested comment (score >= 6) get inline buttons:
      [💬 Use this comment]   [⏭ Skip]

    Posts below threshold are shown as read-only intel cards.
    """
    timestamp = result.get("timestamp", "")
    leaders   = result.get("leaders", [])
    posts     = result.get("posts", [])
    pdf_path  = result.get("pdf_path", "")

    header = (
        f"🐦 *X Deep Monitor — {timestamp}*\n"
        f"Leaders: *{', '.join(leaders)}*\n"
        f"Posts found: *{len(posts)}* | "
        f"With comment suggestions: *{sum(1 for p in posts if p.get('comment'))}*\n\n"
        f"_Scroll through each post below — tap_ 💬 _to use a suggested comment._"
    )
    await message.reply_text(header, parse_mode="Markdown")

    # Send PDF if available
    if pdf_path:
        try:
            with open(pdf_path, "rb") as f:
                await message.reply_document(
                    document=f,
                    caption=f"📄 Full report — {', '.join(leaders)} — {timestamp}",
                )
        except Exception as e:
            logging.warning(f"Could not send monitor PDF: {e}")

    # Send one card per post
    current_leader = None
    for post in posts:
        leader  = post.get("leader", "")
        handle  = post.get("handle", "")
        cat     = post.get("category", "").replace("_", " ").title()
        pnum    = post.get("post_number", "?")
        summary = post.get("post_summary", "")
        insight = post.get("key_insight", "")
        score   = post.get("relevance_score", "?")
        stype   = post.get("signal_type", "").replace("_", " ")
        date    = post.get("approximate_date", "")
        comment = post.get("comment", "")

        # Leader separator header (once per leader)
        if leader != current_leader:
            current_leader = leader
            await message.reply_text(
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"*{leader}* ({handle})  ·  {cat}",
                parse_mode="Markdown",
            )

        # Post card
        card = (
            f"*Post {pnum}*  ·  _{date}_  ·  Score *{score}/10*  ·  {stype}\n\n"
            f"{summary}\n\n"
            f"💡 _{insight}_"
        )

        if comment:
            # Store comment for approval (include db ref + comment_id for persistence)
            token = uuid.uuid4().hex[:12]
            pending_comments[token] = {
                "comment":    comment,
                "leader":     leader,
                "handle":     handle,
                "comment_id": post.get("comment_id"),   # DB row id (None if DB save failed)
                "db":         result.get("db"),          # ResearchEngine.db reference
            }
            card += f"\n\n💬 *Suggested reply:*\n`{comment}`"
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("💬 Use this comment", callback_data=f"cm_use:{token}"),
                InlineKeyboardButton("⏭ Skip",             callback_data=f"cm_skip:{token}"),
            ]])
            await message.reply_text(card, parse_mode="Markdown", reply_markup=keyboard)
        else:
            # Read-only card — no comment suggestion (score < 6)
            await message.reply_text(card, parse_mode="Markdown")


# ── Agenda diária — envio de aprovação por plataforma ─────────────────────────

def _send_agenda_approval_sync(bot_token: str, chat_id: str, post: dict, image_path: str = None) -> str:
    """
    Envia post da agenda para aprovação no grupo Telegram correto via HTTP direto.
    Retorna o token de aprovação gerado.
    Usada pelo scheduler (thread separada, sem async).
    """
    import httpx as _httpx

    token = uuid.uuid4().hex[:12]
    pending_agenda[token] = {
        "post_id":    post.get("id", ""),
        "platform":   post.get("platform", ""),
        "draft_text": post.get("draft_text", ""),
        "topic":      post.get("topic", ""),
        "image_path": image_path,
    }

    platform_icon = {"x": "🐦", "linkedin": "💼", "instagram": "📸"}.get(post.get("platform", ""), "📌")
    caption = (
        f"{platform_icon} *Aprovação de post — {post.get('platform', '').upper()}*\n"
        f"*Tema:* {post.get('topic', '')}\n"
        f"*Pillar:* {post.get('pillar', '—')}\n"
        f"*Data:* {post.get('scheduled_date', '—')}\n\n"
        f"{post.get('draft_text', '')[:1000]}"
        + ("…" if len(post.get("draft_text", "")) > 1000 else "")
    )

    # Inline keyboard com botões de aprovação
    keyboard = {
        "inline_keyboard": [[
            {"text": "✅ Aprovar",  "callback_data": f"agenda_approve:{token}"},
            {"text": "❌ Rejeitar", "callback_data": f"agenda_reject:{token}"},
        ]]
    }

    import json as _json
    base = f"https://api.telegram.org/bot{bot_token}"

    try:
        if image_path:
            with open(image_path, "rb") as img:
                r = _httpx.post(f"{base}/sendPhoto", data={
                    "chat_id":      chat_id,
                    "caption":      caption[:1024],
                    "parse_mode":   "Markdown",
                    "reply_markup": _json.dumps(keyboard),
                }, files={"photo": img}, timeout=20)
        else:
            r = _httpx.post(f"{base}/sendMessage", json={
                "chat_id":      chat_id,
                "text":         caption[:4096],
                "parse_mode":   "Markdown",
                "reply_markup": keyboard,
            }, timeout=15)
        r.raise_for_status()
    except Exception as e:
        logging.error(f"[agenda] Falha ao enviar aprovação para {chat_id}: {e}")
        pending_agenda.pop(token, None)
        return ""

    return token


def _run_daily_agenda(bot_token: str) -> None:
    """
    Scheduler diário: roda toda manhã às 8h (horário de Brasília = UTC-3).
    Para cada plataforma (X, LinkedIn, Instagram):
      1. Busca posts do dia no Supabase (agenda.posts)
      2. Solicita imagem ao visual_agent
      3. Envia para aprovação no grupo Telegram correto
    """
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(__file__))

    # Importar db com fallback seguro
    try:
        from db import get_agenda_posts_today, update_agenda_post
        db_ok = True
    except Exception as e:
        logging.error(f"[agenda] Falha ao importar db.py: {e}")
        db_ok = False

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    logging.info(f"[agenda] Iniciando envio diário de aprovações — {now_str}")

    if not db_ok:
        logging.warning("[agenda] Supabase indisponível — agenda diária ignorada")
        return

    for platform in ("x", "linkedin", "instagram"):
        chat_id = AGENDA_CHAT_IDS.get(platform, "")
        if not chat_id:
            logging.warning(f"[agenda] CHAT_ID não configurado para {platform}")
            continue

        try:
            posts = get_agenda_posts_today(platform=platform)
        except Exception as e:
            logging.error(f"[agenda] Erro ao buscar posts do dia ({platform}): {e}")
            continue

        if not posts:
            logging.info(f"[agenda] Nenhum post agendado para hoje — {platform}")
            continue

        for post in posts:
            post_id = post.get("id", "")

            # Marcar como pending_approval no Supabase
            try:
                update_agenda_post(post_id=post_id, status="pending_approval")
            except Exception as e:
                logging.warning(f"[agenda] Falha ao atualizar status ({post_id}): {e}")

            # Solicitar imagem ao visual_agent (best-effort)
            image_path = None
            image_prompt = post.get("image_prompt", "")
            if image_prompt:
                try:
                    vis_result = visual_agent.run({
                        "action":       "generate",
                        "platform":     platform,
                        "content_type": "thought_leadership",
                        "concept":      image_prompt,
                    })
                    if vis_result.get("status") == "success":
                        payload = vis_result.get("payload", {})
                        if isinstance(payload, dict):
                            image_path = payload.get("image_path")
                except Exception as e:
                    logging.warning(f"[agenda] visual_agent falhou para {post_id}: {e}")

            # Enviar para aprovação no grupo correto
            _send_agenda_approval_sync(bot_token, chat_id, post, image_path)
            time.sleep(2)   # pausa entre posts para não sobrecarregar o Telegram

    logging.info(f"[agenda] Envio diário de aprovações concluído — {now_str}")


def _start_daily_agenda_scheduler(bot_token: str) -> None:
    """
    Inicia thread de scheduler que roda _run_daily_agenda todos os dias às 8h BRT (11h UTC).
    Usa polling simples — verifica a hora a cada 60 segundos.
    """
    TARGET_HOUR_UTC = 11   # 8h BRT = 11h UTC (UTC-3)
    TARGET_MIN_UTC  = 0

    def _loop():
        fired_today = None
        while True:
            try:
                now = datetime.now(timezone.utc)
                today = now.date()
                if (
                    now.hour == TARGET_HOUR_UTC
                    and now.minute == TARGET_MIN_UTC
                    and fired_today != today
                ):
                    fired_today = today
                    _run_daily_agenda(bot_token)
            except Exception as e:
                logging.error(f"[agenda] Erro no scheduler: {e}")
            time.sleep(60)

    t = threading.Thread(target=_loop, daemon=True, name="agenda-scheduler")
    t.start()
    logging.info("[agenda] Scheduler diário iniciado — dispara às 8h BRT (11h UTC)")


# ── Telegram handler ────────────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id   = str(update.effective_user.id)
    user_text = update.message.text

    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id,
        action="typing",
    )

    # ── Verificar se é feedback de reescrita do X post ───────────────────────
    rewrite_token = context.chat_data.pop("pending_rewrite_token", None)
    if rewrite_token and rewrite_token in pending_posts:
        post_data = pending_posts.get(rewrite_token, {})
        post_id   = post_data.get("post_id", "")
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")

        result = x_agent.run({
            "action":       "rewrite",
            "post_id":      post_id,
            "instructions": user_text,
        })
        new_post = result.get("payload", {}) if result.get("status") == "success" else {}

        if new_post and "draft_en" in new_post:
            # Atualiza pending_posts com novo conteúdo
            pending_posts[rewrite_token].update({
                "draft_en":   new_post["draft_en"],
                "draft_ptbr": new_post["draft_ptbr"],
                "image_prompt": new_post.get("image_prompt", post_data.get("image_prompt", "")),
                "content":    new_post["draft_en"],
                "content_pt": new_post["draft_ptbr"],
                "stage":      "text",
                "image_path": None,
            })
            await _send_x_text_approval(update.message, new_post)
        else:
            err = new_post.get("error", "Erro desconhecido") if isinstance(new_post, dict) else str(new_post)
            await _send(update, f"❌ Reescrita falhou: {err}")
        return

    # A button press may have pre-set the route for the next message
    pending = context.user_data.pop("pending_route", None)
    route = pending if pending else _detect_route(user_text)

    # ── Orchestrator directives ──────────────────────────────────────────────
    if route == "orchestrator":
        first_word = user_text.strip().split()[0].lower()
        text_lower = user_text.lower()
        # Detectar intenção de listar agentes em PT-BR ou EN
        _list_triggers = (
            "list", "listar", "agentes ativos", "quais agentes",
            "agentes cadastrados", "ver agentes", "mostrar agentes",
            "agentes disponíveis",
        )
        if first_word in ("list", "status", "disable", "pipeline", "rebuild") \
                or any(t in text_lower for t in _list_triggers):
            result = run_command("list" if any(t in text_lower for t in _list_triggers[1:]) else user_text)
        else:
            result = orchestrate(user_text)
        await _send(update, f"⚙️ *Orchestrator result:*\n\n{result}")
        return

    # ── Maintain per-user history ────────────────────────────────────────────
    if user_id not in conversation_history:
        conversation_history[user_id] = []
    conversation_history[user_id].append({"role": "user", "content": user_text})
    history = conversation_history[user_id][-10:]

    reply      = None
    model_used = None

    try:
        if route == "x":
            lower = user_text.lower()
            if "start" in lower:
                result = x_agent.run({"action": "start"})
            elif "stop" in lower:
                result = x_agent.run({"action": "stop"})
            elif "calendar" in lower:
                result = x_agent.run({"action": "calendar"})
            else:
                result = x_agent.run({"action": "post_now"})
            if result["status"] == "success":
                payload_data = result["payload"]
                # post_now returns a structured dict → route to approval flow
                if isinstance(payload_data, dict) and "post_id" in payload_data:
                    await _stage_x_post_for_approval(update.message, payload_data)
                    reply = None
                elif isinstance(payload_data, dict) and "error" in payload_data:
                    reply = f"❌ {payload_data['error']}"
                else:
                    reply = str(payload_data)
                model_used = "claude"
            else:
                reply = f"❌ X agent error: {result['payload'].get('error', 'unknown')}"
                model_used = "claude"

        elif route == "linkedin":
            # On-demand post generation (research is handled by research_engine)
            result = linkedin_agent.run({"action": "post", "topic": user_text, "history": history})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                # agent failed — fall through to inline fallback
                logging.warning(f"linkedin_agent error: {result['payload']}")

        elif route == "instagram":
            # On-demand brief generation (research is handled by research_engine)
            result = instagram_agent.run({"action": "brief", "topic": user_text, "history": history})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                logging.warning(f"instagram_agent error: {result['payload']}")

        elif route == "crypto":
            lower = user_text.lower()

            # Natural language balance questions → query_balance (Claude answers
            # with live data injected as context)
            BALANCE_QUESTION_WORDS = (
                "how much", "quanto", "cuánto", "what's my", "qual",
                "do i have", "tenho", "tengo", "show me", "me mostra",
                "my eth", "my btc", "my bnb", "my sol", "my xrp",
                "my usdt", "my balance", "meu saldo", "mi saldo",
                "how many", "quantos", "cuántos", "worth", "value",
                "total", "portfolio value",
            )
            is_balance_question = any(w in lower for w in BALANCE_QUESTION_WORDS)

            if "start" in lower and "trading" in lower:
                action   = "start"
                payload  = {"action": action}
            elif "stop" in lower and "trading" in lower:
                action   = "stop"
                payload  = {"action": action}
            elif "open order" in lower or "pending order" in lower or "ordens abertas" in lower:
                action   = "open_orders"
                payload  = {"action": action}
            elif any(w in lower for w in (
                "portfolio history", "histórico portfolio", "equity",
                "equity curve", "patrimônio", "evolução", "crescimento",
                "snapshot", "portfolio snapshot",
            )):
                action   = "portfolio_history"
                payload  = {"action": action, "limit": 10}
            elif any(w in lower for w in (
                "position", "positions", "posição", "posições",
                "cost basis", "avg cost", "custo médio", "preço médio",
                "p&l", "pnl", "ganho", "perda",
            )):
                action   = "positions"
                payload  = {"action": action}
            elif "trade history" in lower or "historico" in lower or "últimas trades" in lower or "last trades" in lower:
                action   = "trade_history"
                payload  = {"action": action}
            elif any(w in lower for w in (
                "resumo", "últimas operações", "últimas trades",
                "last operations", "last trades", "operações", "on-demand",
            )) or ("report" in lower and "daily" not in lower):
                action   = "report"
                payload  = {"action": action, "limit": 10}
            elif "daily report" in lower or ("report" in lower and "daily" in lower):
                action   = "daily_report"
                payload  = {"action": action}
            elif "scan" in lower or ("arb" in lower and "arbitrage" not in lower) or "arbitrage" in lower:
                action   = "scan"
                payload  = {"action": action}
            elif any(w in lower for w in ("token whitelist", "token list", "tradable tokens", "whitelist")):
                action   = "tokens"
                payload  = {"action": action}
            elif re.search(r'\b(add|adicionar)\s+token\b', lower):
                # "add token ETH", "Add token sol", "adicionar token BTC"
                # Extract the last whitespace-separated word as the symbol
                m = re.search(r'\b(add|adicionar)\s+token\s+([A-Za-z0-9]+)', lower)
                token = m.group(2).upper() if m else ""
                action  = "add_token"
                payload = {"action": action, "token": token}
            elif re.search(r'\b(remove|remover|delete|del)\s+token\b', lower):
                # "remove token MANA", "remover token sol"
                m = re.search(r'\b(remove|remover|delete|del)\s+token\s+([A-Za-z0-9]+)', lower)
                token = m.group(2).upper() if m else ""
                action  = "remove_token"
                payload = {"action": action, "token": token}
            elif is_balance_question:
                # Pass the original question so Claude can answer it precisely
                action   = "query_balance"
                payload  = {"action": action, "question": user_text}
            elif "balance" in lower or "portfolio" in lower:
                action   = "balances"
                payload  = {"action": action}
            else:
                action   = "status"
                payload  = {"action": action}

            result = crypto_agent.run(payload)
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                reply = f"❌ Crypto agent error: {result['payload'].get('error', 'unknown')}"
                model_used = "claude"

        elif route == "research":
            lower = user_text.lower()
            if "stop" in lower:
                action = "stop"
            elif "start" in lower:
                action = "start"
            elif "status" in lower:
                action = "status"
            elif any(w in lower for w in ("x post", "tweet", "x content")):
                action = "x_post"
            elif any(w in lower for w in ("linkedin", "li post")):
                action = "linkedin_post"
            elif any(w in lower for w in ("instagram", "insta", "ig brief")):
                action = "instagram_brief"
            else:
                action = "research"
            result = research_engine.run({"action": action})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                reply = f"❌ Research Engine error: {result['payload'].get('error','unknown')}"
                model_used = "claude"

        elif route == "visual":
            # Platform from button pre-selection takes priority, then text detection
            lower = user_text.lower()
            platform = context.user_data.pop("visual_platform", None)
            if not platform:
                if "linkedin" in lower:
                    platform = "linkedin"
                elif any(p in lower for p in ("instagram", "insta")):
                    platform = "instagram"
                else:
                    platform = "x"  # default

            # Infer content type from keywords
            if any(w in lower for w in ("carrossel", "carousel")):
                content_type = "carrossel"
            elif any(w in lower for w in ("cta", "call to action", "chamada")):
                content_type = "cta"
            elif any(w in lower for w in ("educativ", "explica", "explain", "what is", "o que é")):
                content_type = "educativo"
            elif any(w in lower for w in ("institucional", "institutional", "empresa", "company")):
                content_type = "institucional"
            elif any(w in lower for w in ("autoridade", "authority", "pessoal", "personal")):
                content_type = "autoridade"
            else:
                content_type = "thought_leadership"

            result = visual_agent.run({
                "action":       "generate",
                "platform":     platform,
                "content_type": content_type,
                "concept":      user_text,
            })
            if result["status"] == "success":
                data = result["payload"]
                if isinstance(data, dict) and "image_path" in data:
                    # Send brief as text, then image as photo
                    brief_text = f"🎨 *Visual Content Architect*\n\n{data['brief']}"
                    for i in range(0, len(brief_text), 4096):
                        await update.message.reply_text(brief_text[i:i+4096], parse_mode="Markdown")
                    # Send image
                    with open(data["image_path"], "rb") as img:
                        await update.message.reply_photo(
                            photo=img,
                            caption=f"🖼 {data['platform']} — {data['size']}",
                        )
                    reply = None  # already sent
                    model_used = "claude"
                else:
                    reply, model_used = str(data), "claude"
            else:
                reply = f"❌ Visual agent error: {result['payload'].get('error', 'unknown')}"
                model_used = "claude"

        elif route == "brand_image":
            lower = user_text.lower()

            # Detectar brand
            if any(w in lower for w in ("transfero", "nextleap", "brz")):
                brand = "transfero"
            elif any(w in lower for w in ("changing lives", "changing_lives", "instituto")):
                brand = "changing_lives"
            elif any(w in lower for w in ("lumi", "projeto lumi")):
                brand = "lumi"
            else:
                brand = "marlyson"

            # Detectar plataforma
            if any(w in lower for w in ("linkedin", "li")):
                platform = "linkedin"
            elif any(w in lower for w in ("instagram", "insta", "ig")):
                platform = "instagram"
            else:
                platform = "x"

            # Detectar provedor
            if "gemini" in lower:
                provider = "gemini"
            elif "grok" in lower:
                provider = "grok"
            elif "dalle" in lower or "dall-e" in lower or "openai" in lower:
                provider = "dalle3"
            else:
                provider = context.user_data.pop("brand_image_provider", "auto")

            platform = context.user_data.pop("brand_image_platform", platform)
            brand    = context.user_data.pop("brand_image_brand",    brand)

            if "status" in lower:
                result = brand_image_agent.run({"action": "status"})
                reply, model_used = result["payload"], "claude"
            elif any(w in lower for w in ("histórico", "history", "últimas imagens")):
                result = brand_image_agent.run({"action": "history", "brand": brand})
                reply, model_used = result["payload"], "claude"
            elif any(w in lower for w in ("prompt only", "só o prompt", "brief only")):
                result = brand_image_agent.run({
                    "action":   "prompt_only",
                    "brand":    brand,
                    "platform": platform,
                    "concept":  user_text,
                })
                if result["status"] == "success":
                    p = result["payload"]
                    reply = (
                        f"📋 *Creative Brief — {brand.upper()} / {platform.upper()}*\n\n"
                        f"*Brief:* {p.get('creative_brief','')}\n\n"
                        f"*Prompt:* `{p.get('image_prompt','')[:600]}`\n\n"
                        f"*Provider sugerido:* {p.get('selected_provider','auto')}"
                    )
                    model_used = "claude"
                else:
                    reply = f"❌ {result['payload'].get('error','unknown')}"
                    model_used = "claude"
            else:
                # Geração completa
                await update.message.reply_text(
                    f"🖼 Gerando imagem de marca...\n"
                    f"_Brand:_ `{brand}` · _Platform:_ `{platform}` · _Provider:_ `{provider}`",
                    parse_mode="Markdown",
                )
                result = brand_image_agent.run({
                    "action":   "generate",
                    "brand":    brand,
                    "platform": platform,
                    "concept":  user_text,
                    "provider": provider,
                })
                if result["status"] == "success":
                    data = result["payload"]
                    caption = (
                        f"🖼 *{data.get('brand','').upper()} — {data.get('platform','').upper()}*\n"
                        f"*Provedor:* {data.get('provider','')}\n"
                        f"*Formato:* {data.get('size','')}\n\n"
                        f"_{data.get('creative_brief','')[:300]}_"
                    )
                    with open(data["image_path"], "rb") as img:
                        await update.message.reply_photo(
                            photo=img,
                            caption=caption,
                            parse_mode="Markdown",
                        )
                    reply = None
                    model_used = "claude"
                else:
                    reply = f"❌ Brand Image Agent error: {result['payload'].get('error','unknown')}"
                    model_used = "claude"

        elif route == "news":
            reply, model_used = _llm_with_fallback(NEWS_SYSTEM_PROMPT, history)

        else:
            # default: no matching route — ask for clarification via Claude
            default_system = (
                "You are the personal AI agent of Márlyson Silva. "
                "You handle LinkedIn posts, Instagram briefs, news summaries, "
                "and agent pipeline directives. "
                "If the request doesn't match any of those, ask one short clarifying question. "
                "Always reply in the same language the user wrote in."
            )
            reply, model_used = _llm_with_fallback(default_system, history)

    except Exception as e:
        if "billing" in str(e):
            await update.message.reply_text(
                "❌ Anthropic API credit issue — please top up at console.anthropic.com"
            )
            return
        logging.error(f"Unhandled error in route={route}: {e}")

    # Visual agent, brand_image agent already sent the photo, or X agent sent approval card
    if reply is None and route in ("visual", "x", "brand_image"):
        return

    # Agent failed and no reply yet — try GPT inline
    if reply is None and route in ("linkedin", "instagram"):
        await update.message.reply_text("⚠️ Claude is busy — switching to GPT fallback...")
        from agents.linkedin_agent.agent import POST_SYSTEM as LI_PROMPT
        from agents.instagram_agent.agent import BRIEF_SYSTEM as IG_PROMPT
        system = LI_PROMPT if route == "linkedin" else IG_PROMPT
        reply, model_used = _call_gpt(system, history), "gpt"

    if reply is None:
        await update.message.reply_text(
            "❌ Both Claude and GPT are unavailable right now. Please try again in a minute."
        )
        return

    conversation_history[user_id].append({"role": "assistant", "content": reply})

    if model_used == "gpt":
        reply += "\n\n_[Response by GPT-4o-mini fallback]_"

    await _send(update, reply)


# ── Menus (2-level navigation) ──────────────────────────────────────────────────
#
#  Level 1 — /start  →  one button per agent
#  Level 2 — press an agent  →  that agent's action submenu  (+  ⬅️ Back)
#
# All callback_data keys:
#   "menu:<agent>"   →  open that agent's submenu
#   "cmd:<action>"   →  execute an action
#   "menu:home"      →  back to Level 1
# ────────────────────────────────────────────────────────────────────────────────

MAIN_MENU = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("🧠 Research Engine",   callback_data="menu:research"),
        InlineKeyboardButton("🐦 X Agent",           callback_data="menu:x"),
    ],
    [
        InlineKeyboardButton("💼 LinkedIn Agent",    callback_data="menu:linkedin"),
        InlineKeyboardButton("📸 Instagram Agent",   callback_data="menu:instagram"),
    ],
    [
        InlineKeyboardButton("🎨 Visual Agent",      callback_data="menu:visual"),
        InlineKeyboardButton("🖼 Brand Image",       callback_data="menu:brand_image"),
    ],
    [
        InlineKeyboardButton("🤖 Crypto Agent",      callback_data="menu:crypto"),
        InlineKeyboardButton("📰 News summary",      callback_data="cmd:news"),
    ],
    [
        InlineKeyboardButton("📋 List agents",       callback_data="cmd:list"),
    ],
])

# ── Per-agent submenus ──────────────────────────────────────────────────────────

BACK_BTN = InlineKeyboardButton("⬅️ Back", callback_data="menu:home")

MENU_RESEARCH = InlineKeyboardMarkup([
    [InlineKeyboardButton("🧠 Run intelligence cycle",   callback_data="cmd:re_research")],
    [InlineKeyboardButton("🐦 Monitor X leaders (top 3)", callback_data="cmd:re_x_monitor")],
    [
        InlineKeyboardButton("▶️ Start engine",          callback_data="cmd:re_start"),
        InlineKeyboardButton("⏹ Stop engine",           callback_data="cmd:re_stop"),
        InlineKeyboardButton("📊 Status",               callback_data="cmd:re_status"),
    ],
    [
        InlineKeyboardButton("🐦 Draft X post",          callback_data="cmd:re_x_post"),
        InlineKeyboardButton("💼 Draft LI post",         callback_data="cmd:re_li_post"),
        InlineKeyboardButton("📸 Draft IG brief",        callback_data="cmd:re_ig_brief"),
    ],
    [
        InlineKeyboardButton("📈 Stats — week",          callback_data="cmd:re_stats_week"),
        InlineKeyboardButton("📈 Stats — month",         callback_data="cmd:re_stats_month"),
        InlineKeyboardButton("📈 Stats — year",          callback_data="cmd:re_stats_year"),
    ],
    [BACK_BTN],
])

MENU_X = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("📅 Post now",             callback_data="cmd:x_post_now"),
        InlineKeyboardButton("📋 Calendar",             callback_data="cmd:x_calendar"),
        InlineKeyboardButton("🔄 Reset calendar",       callback_data="cmd:x_reset_calendar"),
    ],
    [
        InlineKeyboardButton("▶️ Start scheduler",      callback_data="cmd:x_start"),
        InlineKeyboardButton("⏹ Stop scheduler",       callback_data="cmd:x_stop"),
    ],
    [BACK_BTN],
])

MENU_LINKEDIN = InlineKeyboardMarkup([
    [InlineKeyboardButton("✍️ Write a post",            callback_data="cmd:linkedin")],
    [BACK_BTN],
])

MENU_INSTAGRAM = InlineKeyboardMarkup([
    [InlineKeyboardButton("✍️ Create a brief",          callback_data="cmd:instagram")],
    [BACK_BTN],
])

MENU_VISUAL = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("🐦 Image for X",          callback_data="cmd:visual_x"),
        InlineKeyboardButton("💼 Image for LinkedIn",   callback_data="cmd:visual_linkedin"),
        InlineKeyboardButton("📸 Image for Instagram",  callback_data="cmd:visual_instagram"),
    ],
    [BACK_BTN],
])

MENU_CRYPTO = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("🤖 Status",               callback_data="cmd:crypto_status"),
        InlineKeyboardButton("💰 Balances",             callback_data="cmd:crypto_balances"),
        InlineKeyboardButton("📌 Positions",            callback_data="cmd:crypto_positions"),
    ],
    [
        InlineKeyboardButton("▶️ Start trading",        callback_data="cmd:crypto_start"),
        InlineKeyboardButton("⏹ Stop trading",         callback_data="cmd:crypto_stop"),
    ],
    [
        InlineKeyboardButton("📊 Daily report",         callback_data="cmd:crypto_report"),
        InlineKeyboardButton("📋 On-demand report",     callback_data="cmd:crypto_on_demand_report"),
    ],
    [
        InlineKeyboardButton("📜 Trade history",        callback_data="cmd:crypto_history"),
        InlineKeyboardButton("🔓 Open orders",          callback_data="cmd:crypto_open_orders"),
        InlineKeyboardButton("📈 Portfolio history",    callback_data="cmd:crypto_portfolio_history"),
    ],
    [
        InlineKeyboardButton("🪙 Token whitelist",      callback_data="cmd:crypto_tokens"),
    ],
    [BACK_BTN],
])

MENU_BRAND_IMAGE = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("🐦 Márlyson × X",         callback_data="cmd:bi_marlyson_x"),
        InlineKeyboardButton("💼 Márlyson × LinkedIn",  callback_data="cmd:bi_marlyson_li"),
        InlineKeyboardButton("📸 Márlyson × Instagram", callback_data="cmd:bi_marlyson_ig"),
    ],
    [
        InlineKeyboardButton("🏦 Transfero × X",        callback_data="cmd:bi_transfero_x"),
        InlineKeyboardButton("🏦 Transfero × LinkedIn", callback_data="cmd:bi_transfero_li"),
        InlineKeyboardButton("🏦 Transfero × Instagram",callback_data="cmd:bi_transfero_ig"),
    ],
    [
        InlineKeyboardButton("💚 Changing Lives",       callback_data="cmd:bi_changing_lives"),
        InlineKeyboardButton("💡 Projeto Lumi",         callback_data="cmd:bi_lumi"),
    ],
    [
        InlineKeyboardButton("📋 Histórico",            callback_data="cmd:bi_history"),
        InlineKeyboardButton("ℹ️ Status",               callback_data="cmd:bi_status"),
    ],
    [BACK_BTN],
])

# Map menu key → (title, markup)
SUBMENUS: dict = {
    "research":    ("🧠 *Research Engine*\n_Unified thought-leadership intelligence · X deep monitor_", MENU_RESEARCH),
    "x":           ("🐦 *X Agent*\n_Calendar posting · scheduler_",                         MENU_X),
    "linkedin":    ("💼 *LinkedIn Agent*\n_On-demand post generation_",                    MENU_LINKEDIN),
    "instagram":   ("📸 *Instagram Agent*\n_On-demand brief generation_",                 MENU_INSTAGRAM),
    "visual":      ("🎨 *Visual Agent*\n_DALL·E 3 HD images for each platform_",          MENU_VISUAL),
    "brand_image": ("🖼 *Brand Image Agent*\n_DALL·E 3 · Gemini · Grok · identidade de marca_", MENU_BRAND_IMAGE),
    "crypto":      ("🤖 *Crypto Agent*\n_Trading · balances · reports · positions_",      MENU_CRYPTO),
}


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 *Agentic Workflow System*\nChoose an agent:",
        parse_mode="Markdown",
        reply_markup=MAIN_MENU,
    )


# ── Button press handler ────────────────────────────────────────────────────────

async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()  # removes the loading spinner on the button

    data = query.data  # e.g. "cmd:list" or "menu:research"

    # ── Level-1 / Level-2 navigation ─────────────────────────────────────────
    if data == "menu:home":
        await query.message.edit_text(
            "👋 *Agentic Workflow System*\nChoose an agent:",
            parse_mode="Markdown",
            reply_markup=MAIN_MENU,
        )
        return

    if data.startswith("menu:"):
        key = data.split(":", 1)[1]
        if key in SUBMENUS:
            title, markup = SUBMENUS[key]
            await query.message.edit_text(
                title,
                parse_mode="Markdown",
                reply_markup=markup,
            )
        return

    # ── Actions ───────────────────────────────────────────────────────────────
    if data == "cmd:list":
        result = run_command("list")
        await query.message.reply_text(f"⚙️ *Agents:*\n\n`{result}`", parse_mode="Markdown")

    elif data == "cmd:news":
        await query.message.reply_text(
            "📰 What topic should I summarise? (send a message)"
        )
        context.user_data["pending_route"] = "news"

    elif data == "cmd:linkedin":
        await query.message.reply_text(
            "💼 What's the topic for the LinkedIn post? (send a message)"
        )
        context.user_data["pending_route"] = "linkedin"

    elif data == "cmd:instagram":
        await query.message.reply_text(
            "📸 What's the topic for the Instagram brief? (send a message)"
        )
        context.user_data["pending_route"] = "instagram"

    # ── Research Engine ───────────────────────────────────────────────────────
    elif data == "cmd:re_research":
        await query.message.reply_text(
            "🧠 Running full intelligence cycle across X · LinkedIn · Instagram…\n"
            "_This takes 1–2 minutes — PDF + content drafts incoming._",
            parse_mode="Markdown",
        )
        result = research_engine.run({"action": "research"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data == "cmd:re_x_monitor":
        await query.message.reply_text(
            "🐦 *X Deep Monitor*\n"
            "_Fetching last 10 posts for 3 thought leaders + generating comment suggestions…_\n"
            "_This takes 2–3 minutes — cards incoming one by one._",
            parse_mode="Markdown",
        )
        result = research_engine.run({"action": "x_monitor"})
        if result["status"] == "success":
            await _send_monitor_results(query.message, result["payload"])
        else:
            err = result["payload"].get("error", "unknown")
            await query.message.reply_text(f"❌ X Monitor error: {err}", parse_mode="Markdown")

    # ── X comment approval ────────────────────────────────────────────────────
    elif data.startswith("cm_use:"):
        token = data.split(":", 1)[1]
        entry = pending_comments.pop(token, None)
        if not entry:
            await query.message.reply_text("⚠️ This comment has already been used or expired.")
            return
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        comment    = entry["comment"]
        handle     = entry["handle"]
        leader     = entry["leader"]
        comment_id = entry.get("comment_id")
        db         = entry.get("db")
        # Persist: mark comment as used in DB
        if db and comment_id:
            try:
                db.mark_comment_used(comment_id, actual_text=comment)
            except Exception as e:
                logging.warning(f"DB mark_comment_used failed: {e}")
        await query.message.reply_text(
            f"✅ *Comment ready to post* on {leader} ({handle}):\n\n"
            f"`{comment}`\n\n"
            f"_Copy the text above and reply to their post on X._",
            parse_mode="Markdown",
        )

    elif data.startswith("cm_skip:"):
        token = data.split(":", 1)[1]
        entry = pending_comments.pop(token, None)
        comment_id = entry.get("comment_id") if entry else None
        db         = entry.get("db")         if entry else None
        # Persist: mark comment as skipped in DB
        if db and comment_id:
            try:
                db.mark_comment_skipped(comment_id)
            except Exception as e:
                logging.warning(f"DB mark_comment_skipped failed: {e}")
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.answer("Skipped ✓", show_alert=False)

    elif data == "cmd:re_start":
        result = research_engine.run({"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_stop":
        result = research_engine.run({"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_status":
        result = research_engine.run({"action": "status"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_x_post":
        await query.message.reply_text("🐦 Drafting X post from latest intelligence…")
        result = research_engine.run({"action": "x_post"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data == "cmd:re_li_post":
        await query.message.reply_text("💼 Drafting LinkedIn post from latest intelligence…")
        result = research_engine.run({"action": "linkedin_post"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data == "cmd:re_ig_brief":
        await query.message.reply_text("📸 Drafting Instagram brief from latest intelligence…")
        result = research_engine.run({"action": "instagram_brief"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data in ("cmd:re_stats_week", "cmd:re_stats_month", "cmd:re_stats_year"):
        period = data.split("_")[-1]   # "week" | "month" | "year"
        result = research_engine.run({"action": "stats", "period": period})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    # ── X agent ───────────────────────────────────────────────────────────────
    elif data == "cmd:x_start":
        result = x_agent.run({"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:x_stop":
        result = x_agent.run({"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:x_post_now":
        # Novo pipeline: gera post baseado no tema do dia
        await query.message.reply_text("📝 Gerando post do dia…")
        result = x_agent.run({"action": "generate_daily"})
        payload = result.get("payload", {}) if result.get("status") == "success" else {}

        if isinstance(payload, dict) and "draft_en" in payload:
            await _send_x_text_approval(query.message, payload)
        elif isinstance(payload, dict) and "error" in payload:
            await query.message.reply_text(f"❌ {payload['error']}")
        elif isinstance(payload, str):
            await query.message.reply_text(payload, parse_mode="Markdown")
        else:
            # Fallback para pipeline legado
            result2 = x_agent.run({"action": "post_now"})
            staged  = result2.get("payload", {})
            if isinstance(staged, dict) and "error" not in staged:
                await _stage_x_post_for_approval(query.message, staged)
            else:
                await query.message.reply_text(f"❌ {staged}", parse_mode="Markdown")

    elif data == "cmd:x_calendar":
        result = x_agent.run({"action": "calendar"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:x_reset_calendar":
        result = x_agent.run({"action": "reset_calendar"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    # ── X approval flow — Etapa 1: Texto ─────────────────────────────────────
    elif data.startswith("xt_approve:"):
        # Texto aprovado → gera imagem automaticamente
        token     = data.split(":", 1)[1]
        post_data = pending_posts.get(token)  # NÃO remove — ainda precisa para imagem

        if not post_data:
            await query.message.reply_text("⚠️ Aprovação expirada ou já processada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        now_iso = datetime.now(timezone.utc).isoformat()
        post_id = post_data.get("post_id", "")

        # Atualiza status no Supabase
        if post_id:
            try:
                from db import update_x_post
                update_x_post(post_id, status="pending_image", text_approved_at=now_iso)
            except Exception:
                pass

        pending_posts[token]["stage"] = "image"

        await query.message.reply_text("✅ Texto aprovado! Gerando imagem…")

        # Gera imagem em background e envia para aprovação
        image_prompt = post_data.get("image_prompt", "")
        theme        = post_data.get("theme", "")

        image_path = x_agent.run({
            "action":       "generate_image",
            "post_id":      post_id,
            "image_prompt": image_prompt,
            "theme":        theme,
        }).get("payload") if post_id else None

        if not image_path and isinstance(image_path, dict):
            image_path = None

        pending_posts[token]["image_path"] = image_path
        await _send_x_image_approval(query.message, token, image_path)

    elif data.startswith("xt_rewrite:"):
        # Usuário quer reescrever o texto
        token = data.split(":", 1)[1]

        if token not in pending_posts:
            await query.message.reply_text("⚠️ Aprovação expirada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        # Marca que o próximo texto neste chat é feedback de reescrita
        context.chat_data["pending_rewrite_token"] = token
        await query.message.reply_text(
            "✏️ *O que devo mudar no texto?*\n_Digite sua sugestão e vou reescrever o post._",
            parse_mode="Markdown",
        )

    elif data.startswith("xt_reject:"):
        token   = data.split(":", 1)[1]
        removed = pending_posts.pop(token, None)

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        if removed and removed.get("post_id"):
            try:
                from db import update_x_post
                update_x_post(removed["post_id"], status="rejected")
            except Exception:
                pass

        await query.message.reply_text("❌ Post rejeitado.")

    # ── X approval flow — Etapa 2: Imagem ────────────────────────────────────
    elif data.startswith("xi_approve:"):
        # Imagem aprovada → marca como approved, pronto para postar
        token     = data.split(":", 1)[1]
        post_data = pending_posts.pop(token, None)

        if not post_data:
            await query.message.reply_text("⚠️ Aprovação expirada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        now_iso = datetime.now(timezone.utc).isoformat()
        post_id = post_data.get("post_id", "")

        if post_id:
            try:
                from db import update_x_post
                update_x_post(post_id,
                    status           = "approved",
                    image_approved_at= now_iso,
                    approved_at      = now_iso,
                )
            except Exception:
                pass

        await query.message.reply_text(
            "✅ *Post aprovado!*\n_Texto e imagem prontos. Use o botão 🐦 Postar no X para publicar._",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🐦 Postar no X agora", callback_data=f"x_post_now:{token}"),
            ]])
        )
        # Recoloca no dict com dados completos para o post_now
        pending_posts[token] = post_data

    elif data.startswith("xi_regen:"):
        # Regenera a imagem
        token     = data.split(":", 1)[1]
        post_data = pending_posts.get(token)

        if not post_data:
            await query.message.reply_text("⚠️ Aprovação expirada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        await query.message.reply_text("🔄 Regenerando imagem…")

        image_prompt = post_data.get("image_prompt", "")
        theme        = post_data.get("theme", "")
        post_id      = post_data.get("post_id", "")

        result = x_agent.run({
            "action":       "generate_image",
            "post_id":      post_id,
            "image_prompt": image_prompt,
            "theme":        theme,
        })
        image_path = result.get("payload") if isinstance(result.get("payload"), str) else None
        pending_posts[token]["image_path"] = image_path
        await _send_x_image_approval(query.message, token, image_path)

    elif data.startswith("xi_cancel:"):
        # Cancela só a imagem — texto continua aprovado
        token = data.split(":", 1)[1]
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text(
            "🖼 Imagem descartada. O texto foi aprovado — gere uma nova imagem quando quiser."
        )

    elif data.startswith("x_post_now:"):
        # Publica no X após ambas as aprovações
        token     = data.split(":", 1)[1]
        post_data = pending_posts.pop(token, None)

        if not post_data:
            await query.message.reply_text("⚠️ Dados do post expirados.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        await query.message.reply_text("⏳ Publicando no X…")

        result = x_agent.run({
            "action":     "post_to_x",
            "post_id":    post_data.get("post_id"),
            "content":    post_data.get("draft_en", post_data.get("content", "")),
            "content_pt": post_data.get("draft_ptbr", post_data.get("content_pt", "")),
            "pillar":     post_data.get("pillar", ""),
            "source":     "supabase",
            "image_path": post_data.get("image_path"),
        })
        payload = result.get("payload", "")
        if result.get("status") == "success":
            await query.message.reply_text(str(payload), parse_mode="Markdown")
        else:
            err = payload.get("error", str(payload)) if isinstance(payload, dict) else str(payload)
            await query.message.reply_text(f"❌ Erro ao postar: {err}")

    # ── X legado (x_approve / x_cancel) — mantido para compatibilidade ───────
    elif data.startswith("x_approve:"):
        token     = data.split(":", 1)[1]
        post_data = pending_posts.pop(token, None)
        if not post_data:
            await query.message.reply_text("⚠️ Aprovação expirada.")
            return
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text("⏳ Publicando no X…")
        result = x_agent.run({"action": "post_to_x", **post_data})
        payload = result.get("payload", "")
        if result.get("status") == "success":
            await query.message.reply_text(str(payload), parse_mode="Markdown")
        else:
            await query.message.reply_text(f"❌ {payload}")

    elif data.startswith("x_cancel:"):
        token   = data.split(":", 1)[1]
        pending_posts.pop(token, None)
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text("Post cancelado.")

    # ── Agenda — aprovação de posts ───────────────────────────────────────────
    elif data.startswith("agenda_approve:"):
        token     = data.split(":", 1)[1]
        entry     = pending_agenda.pop(token, None)

        if entry is None:
            await query.message.reply_text("⚠️ Esta aprovação expirou ou já foi processada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        post_id  = entry.get("post_id", "")
        platform = entry.get("platform", "")
        text     = entry.get("draft_text", "")
        platform_icon = {"x": "🐦", "linkedin": "💼", "instagram": "📸"}.get(platform, "📌")

        # Atualizar Supabase — status approved
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            from db import update_agenda_post as _upd
            _upd(post_id=post_id, status="approved", approved_at=now_iso)
        except Exception as e:
            logging.warning(f"[agenda] Falha ao atualizar aprovação no Supabase: {e}")

        await query.message.reply_text(
            f"{platform_icon} *Post aprovado!*\n\n"
            f"_Publicação na plataforma {platform.upper()} ainda requer integração de API._\n\n"
            f"Texto aprovado:\n`{text[:800]}`",
            parse_mode="Markdown",
        )

    elif data.startswith("agenda_reject:"):
        token = data.split(":", 1)[1]
        entry = pending_agenda.pop(token, None)

        if entry is None:
            await query.message.reply_text("⚠️ Esta aprovação expirou ou já foi processada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        post_id  = entry.get("post_id", "")
        platform = entry.get("platform", "")
        platform_icon = {"x": "🐦", "linkedin": "💼", "instagram": "📸"}.get(platform, "📌")

        # Atualizar Supabase — status rejected
        try:
            from db import update_agenda_post as _upd
            _upd(post_id=post_id, status="rejected", rejection_reason="Rejeitado manualmente via Telegram")
        except Exception as e:
            logging.warning(f"[agenda] Falha ao atualizar rejeição no Supabase: {e}")

        await query.message.reply_text(
            f"{platform_icon} Post rejeitado.\n"
            f"_Quer reformular? Digite o tema no chat ou acesse a agenda no Supabase._",
            parse_mode="Markdown",
        )

    # ── Visual agent ──────────────────────────────────────────────────────────
    elif data in ("cmd:visual_x", "cmd:visual_linkedin", "cmd:visual_instagram"):
        platform_map = {
            "cmd:visual_x":         ("x",         "X (Twitter)"),
            "cmd:visual_linkedin":  ("linkedin",  "LinkedIn"),
            "cmd:visual_instagram": ("instagram", "Instagram"),
        }
        platform_key, platform_label = platform_map[data]
        await query.message.reply_text(
            f"🎨 *Visual Content Architect — {platform_label}*\n\n"
            f"Send me the post concept or text and I'll generate a strategic image for it.\n"
            f"_Include keywords like 'educativo', 'carrossel', 'cta' or 'thought leadership' "
            f"to shape the content type._",
            parse_mode="Markdown",
        )
        context.user_data["pending_route"]    = "visual"
        context.user_data["visual_platform"]  = platform_key

    # ── Brand Image Agent ─────────────────────────────────────────────────────
    elif data.startswith("cmd:bi_"):
        parts    = data.replace("cmd:bi_", "").split("_")
        # parse brand e platform do callback
        _bi_brand_map = {
            "marlyson":     "marlyson",
            "transfero":    "transfero",
            "changing":     "changing_lives",  # cmd:bi_changing_lives
            "lumi":         "lumi",
        }
        _bi_plat_map  = {"x": "x", "li": "linkedin", "ig": "instagram"}

        if data == "cmd:bi_status":
            result = brand_image_agent.run({"action": "status"})
            await query.message.reply_text(result["payload"], parse_mode="Markdown")
            return

        if data == "cmd:bi_history":
            result = brand_image_agent.run({"action": "history", "limit": 10})
            await query.message.reply_text(result["payload"], parse_mode="Markdown")
            return

        if data == "cmd:bi_changing_lives":
            bi_brand    = "changing_lives"
            bi_platform = "instagram"
        elif data == "cmd:bi_lumi":
            bi_brand    = "lumi"
            bi_platform = "instagram"
        else:
            # cmd:bi_{brand}_{platform}
            bi_brand    = _bi_brand_map.get(parts[0], "marlyson")
            bi_platform = _bi_plat_map.get(parts[-1], "x")

        await query.message.reply_text(
            f"🖼 *Brand Image Agent — {bi_brand.upper()} × {bi_platform.upper()}*\n\n"
            f"Descreva o conceito do post e vou gerar a imagem com identidade de marca.\n"
            f"_Inclua palavras como 'editorial', 'fotorrealista', 'artístico' para direcionar o provedor._",
            parse_mode="Markdown",
        )
        context.user_data["pending_route"]        = "brand_image"
        context.user_data["brand_image_brand"]    = bi_brand
        context.user_data["brand_image_platform"] = bi_platform

    elif data == "cmd:crypto_status":
        result = crypto_agent.run({"action": "status"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_balances":
        result = crypto_agent.run({"action": "balances"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_start":
        result = crypto_agent.run({"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_stop":
        result = crypto_agent.run({"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_report":
        result = crypto_agent.run({"action": "daily_report"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_history":
        result = crypto_agent.run({"action": "trade_history", "limit": 10})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_open_orders":
        result = crypto_agent.run({"action": "open_orders"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_on_demand_report":
        result = crypto_agent.run({"action": "report", "limit": 10})
        # Split long reports (Telegram 4096 char limit)
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_positions":
        result = crypto_agent.run({"action": "positions"})
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_portfolio_history":
        result = crypto_agent.run({"action": "portfolio_history", "limit": 10})
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_tokens":
        result = crypto_agent.run({"action": "tokens"})
        payload = result["payload"]
        # Append usage hint so the user knows how to add/remove
        payload += (
            "\n\n_To add a token:_ send `add token ETH` in chat\n"
            "_To remove a token:_ send `remove token MANA` in chat"
        )
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")


async def _send(update: Update, text: str):
    for i in range(0, len(text), 4096):
        await update.message.reply_text(text[i : i + 4096])


# ── Entry point ─────────────────────────────────────────────────────────────────

def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN not found in .env file")
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY not found in .env file")
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY not found in .env file")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", handle_start))
    app.add_handler(CallbackQueryHandler(handle_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # ⚠️  Crypto agent: DESABILITADO — aguardando configuração de IP fixo.
    # Para reativar: descomente a linha abaixo e reinicie o bot.
    # crypto_agent.start_scheduler()

    # Auto-start unified Research Engine (replaces individual platform schedulers)
    # x_agent, instagram_agent, linkedin_agent schedulers are available on-demand
    # via their individual buttons but no longer auto-started at boot.
    research_engine.start_scheduler()

    # X calendar scheduler still runs independently (for timed posting)
    x_agent.start_scheduler()

    # Scheduler diário de agenda: dispara às 8h BRT (11h UTC)
    # Busca posts do dia no Supabase, gera imagem e envia para aprovação nos grupos Telegram
    _start_daily_agenda_scheduler(token)

    print("🤖 Agent running — Research Engine | X | LinkedIn | Instagram | Visual | News | Crypto")
    print("📡 Listening for Telegram messages...")
    print("📈 Crypto agent scanning every 5 min — Momentum + Arbitrage active")
    print("🧠 Research Engine scanning every 6h — X · LinkedIn · Instagram thought leaders")
    print("📅 X agent calendar posting scheduler active")
    print("📋 Daily agenda scheduler active — fires at 8h BRT (11h UTC)")
    app.run_polling()


if __name__ == "__main__":
    main()
