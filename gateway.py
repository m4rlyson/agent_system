"""
gateway.py — Telegram entry point for the agentic workflow system.
            Evolved from agent_telegram.py: agents are now called via HTTP
            instead of direct class instantiation. Falls back to direct
            class instantiation if the agent server is not running.

Routes incoming messages to the correct specialist agent:
  - research_engine  → Unified thought-leadership intelligence + X deep monitor
  - x_agent          → Content calendar, image generation, Twitter posting
  - linkedin_agent   → On-demand LinkedIn post generation
  - instagram_agent  → On-demand Instagram content briefs
  - visual_agent     → DALL·E 3 HD image generation per platform
  - crypto_agent     → Trading · balances · reports · positions
  - news (inline)    → News summary via Claude/GPT
  - orchestrator     → Agent pipeline directives

SCHEDULER CONTROL:
  All agent schedulers start DISABLED. Use Telegram commands or the
  Schedulers menu to activate them one by one.

Usage:
    python gateway.py
"""

import os
import re
import time
import uuid
import logging
import threading
from datetime import datetime, timezone
from typing import Optional

import httpx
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

# ── Fallback agent instances (used when HTTP server is not running) ─────────────
from agents.linkedin_agent.agent import LinkedinAgent
from agents.instagram_agent.agent import InstagramAgent
from agents.x_agent.agent import XAgent
from agents.crypto_agent.agent import CryptoAgent
from agents.visual_agent.agent import VisualAgent
from agents.research_engine.agent import ResearchEngine
from agents.brand_image_agent.agent import BrandImageAgent

anthropic_client = Anthropic()
openai_client    = OpenAI()

# Fallback instances — instantiated only if needed by fallback
_fallback_linkedin_agent  = None
_fallback_instagram_agent = None
_fallback_x_agent         = None
_fallback_crypto_agent    = None
_fallback_visual_agent    = None
_fallback_research_engine = None
_fallback_brand_image_agent = None


def _get_fallback(name: str):
    """Lazily instantiate fallback agent instances."""
    global _fallback_linkedin_agent, _fallback_instagram_agent, _fallback_x_agent
    global _fallback_crypto_agent, _fallback_visual_agent, _fallback_research_engine
    global _fallback_brand_image_agent

    if name == "linkedin" and _fallback_linkedin_agent is None:
        _fallback_linkedin_agent = LinkedinAgent()
    if name == "instagram" and _fallback_instagram_agent is None:
        _fallback_instagram_agent = InstagramAgent()
    if name == "x" and _fallback_x_agent is None:
        _fallback_x_agent = XAgent()
    if name == "crypto" and _fallback_crypto_agent is None:
        _fallback_crypto_agent = CryptoAgent()
    if name == "visual" and _fallback_visual_agent is None:
        _fallback_visual_agent = VisualAgent()
    if name == "research" and _fallback_research_engine is None:
        _fallback_research_engine = ResearchEngine()
    if name == "brand_image" and _fallback_brand_image_agent is None:
        _fallback_brand_image_agent = BrandImageAgent()

    return {
        "linkedin":    _fallback_linkedin_agent,
        "instagram":   _fallback_instagram_agent,
        "x":           _fallback_x_agent,
        "crypto":      _fallback_crypto_agent,
        "visual":      _fallback_visual_agent,
        "research":    _fallback_research_engine,
        "brand_image": _fallback_brand_image_agent,
    }.get(name)


# ── Agent HTTP ports ─────────────────────────────────────────────────────────────

AGENT_PORTS = {
    "linkedin":    8001,
    "instagram":   8002,
    "x":           8003,
    "crypto":      8004,
    "visual":      8005,
    "research":    8006,
    "brand_image": 8007,
}

# Per-user conversation history (shared across all tasks for context continuity)
conversation_history: dict = {}

# ── X approval flow state ─────────────────────────────────────────────────────
pending_posts: dict = {}

# ── X comment approval state ──────────────────────────────────────────────────
pending_comments: dict = {}

# ── Agenda approval state ─────────────────────────────────────────────────────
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


# ── HTTP agent call helpers ──────────────────────────────────────────────────────

async def call_agent(agent_name: str, payload: dict) -> dict:
    """
    Call an agent via HTTP. Falls back to direct class instantiation if
    the agent server is not running.
    """
    port = AGENT_PORTS.get(agent_name)
    if not port:
        return {"status": "error", "payload": {"error": f"Unknown agent: {agent_name}"}}

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"http://localhost:{port}/run", json=payload)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        logging.warning(f"[gateway] {agent_name} HTTP call failed (port {port}): {e} — using fallback")
        fallback = _get_fallback(agent_name)
        if fallback:
            try:
                return fallback.run(payload)
            except Exception as fe:
                return {"status": "error", "payload": {"error": str(fe)}}
        return {"status": "error", "payload": {"error": str(e)}}


def call_agent_sync(agent_name: str, payload: dict) -> dict:
    """
    Synchronous version of call_agent — used in scheduler threads.
    """
    port = AGENT_PORTS.get(agent_name)
    if not port:
        return {"status": "error", "payload": {"error": f"Unknown agent: {agent_name}"}}

    try:
        resp = httpx.post(f"http://localhost:{port}/run", json=payload, timeout=120.0)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        logging.warning(f"[gateway] {agent_name} HTTP call failed (port {port}): {e} — using fallback")
        fallback = _get_fallback(agent_name)
        if fallback:
            try:
                return fallback.run(payload)
            except Exception as fe:
                return {"status": "error", "payload": {"error": str(fe)}}
        return {"status": "error", "payload": {"error": str(e)}}


async def call_scheduler_http(agent_name: str, action: str, config: dict = None) -> dict:
    """
    Control an agent's scheduler via HTTP.
    action: "start" | "stop" | "status" | "config"
    """
    port = AGENT_PORTS.get(agent_name)
    if not port:
        return {"error": f"Unknown agent: {agent_name}"}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            if action == "start":
                resp = await client.post(f"http://localhost:{port}/scheduler/start")
            elif action == "stop":
                resp = await client.post(f"http://localhost:{port}/scheduler/stop")
            elif action == "status":
                resp = await client.get(f"http://localhost:{port}/scheduler/status")
            elif action == "config":
                resp = await client.post(f"http://localhost:{port}/scheduler/config", json=config or {})
            else:
                return {"error": f"Unknown scheduler action: {action}"}
            return resp.json()
    except Exception as e:
        return {"error": f"Agent {agent_name} (port {port}) not responding: {e}"}


async def get_all_scheduler_status() -> dict:
    """Get scheduler status for all agents that have schedulers."""
    schedulers = ["x", "crypto", "research"]
    results = {}
    for name in schedulers:
        port = AGENT_PORTS[name]
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"http://localhost:{port}/health")
                data = resp.json()
                results[name] = data.get("scheduler", "unknown")
        except Exception:
            results[name] = "offline"
    return results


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
    reply = _call_claude(system, history)
    if reply:
        return reply, "claude"
    reply = _call_gpt(system, history)
    if reply:
        return reply, "gpt"
    return None, None


# ── X approval flow helpers (2-step: texto → imagem) ────────────────────────────

async def _send_x_text_approval(message, post_data: dict) -> None:
    token = uuid.uuid4().hex[:12]

    pending_posts[token] = {
        "post_id":      post_data.get("post_id", ""),
        "draft_en":     post_data.get("draft_en", post_data.get("content_en", "")),
        "draft_ptbr":   post_data.get("draft_ptbr", post_data.get("content_pt", "")),
        "image_prompt": post_data.get("image_prompt", ""),
        "theme":        post_data.get("theme", ""),
        "stage":        "text",
        "image_path":   None,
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

    await message.reply_text(
        f"{caption}\n\n⚠️ _Imagem não pôde ser carregada — clique 🔄 para tentar novamente_",
        parse_mode   = "Markdown",
        reply_markup = keyboard,
    )


async def _stage_x_post_for_approval(message, staged: dict) -> None:
    if "content_en" in staged and "draft_en" not in staged:
        staged["draft_en"]   = staged["content_en"]
        staged["draft_ptbr"] = staged.get("content_pt", "")
    await _send_x_text_approval(message, staged)


# ── X monitor — send per-post cards with comment approval buttons ───────────────

async def _send_monitor_results(message, result: dict) -> None:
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

    if pdf_path:
        try:
            with open(pdf_path, "rb") as f:
                await message.reply_document(
                    document=f,
                    caption=f"📄 Full report — {', '.join(leaders)} — {timestamp}",
                )
        except Exception as e:
            logging.warning(f"Could not send monitor PDF: {e}")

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

        if leader != current_leader:
            current_leader = leader
            await message.reply_text(
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"*{leader}* ({handle})  ·  {cat}",
                parse_mode="Markdown",
            )

        card = (
            f"*Post {pnum}*  ·  _{date}_  ·  Score *{score}/10*  ·  {stype}\n\n"
            f"{summary}\n\n"
            f"💡 _{insight}_"
        )

        if comment:
            token = uuid.uuid4().hex[:12]
            pending_comments[token] = {
                "comment":    comment,
                "leader":     leader,
                "handle":     handle,
                "comment_id": post.get("comment_id"),
                "db":         None,  # DB reference not available over HTTP
            }
            card += f"\n\n💬 *Suggested reply:*\n`{comment}`"
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("💬 Use this comment", callback_data=f"cm_use:{token}"),
                InlineKeyboardButton("⏭ Skip",             callback_data=f"cm_skip:{token}"),
            ]])
            await message.reply_text(card, parse_mode="Markdown", reply_markup=keyboard)
        else:
            await message.reply_text(card, parse_mode="Markdown")


# ── Agenda diária — envio de aprovação por plataforma ─────────────────────────

def _send_agenda_approval_sync(bot_token: str, chat_id: str, post: dict, image_path: str = None) -> str:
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
                r = httpx.post(f"{base}/sendPhoto", data={
                    "chat_id":      chat_id,
                    "caption":      caption[:1024],
                    "parse_mode":   "Markdown",
                    "reply_markup": _json.dumps(keyboard),
                }, files={"photo": img}, timeout=20)
        else:
            r = httpx.post(f"{base}/sendMessage", json={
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
    Scheduler diário: roda toda manhã às 8h BRT (11h UTC).
    Calls visual_agent via HTTP with fallback.
    """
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

            try:
                update_agenda_post(post_id=post_id, status="pending_approval")
            except Exception as e:
                logging.warning(f"[agenda] Falha ao atualizar status ({post_id}): {e}")

            # Request image via HTTP (sync) with fallback
            image_path = None
            image_prompt = post.get("image_prompt", "")
            if image_prompt:
                try:
                    vis_result = call_agent_sync("visual", {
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

            _send_agenda_approval_sync(bot_token, chat_id, post, image_path)
            time.sleep(2)

    logging.info(f"[agenda] Envio diário de aprovações concluído — {now_str}")


def _start_daily_agenda_scheduler(bot_token: str) -> None:
    TARGET_HOUR_UTC = 11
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

        result = await call_agent("x", {
            "action":       "rewrite",
            "post_id":      post_id,
            "instructions": user_text,
        })
        new_post = result.get("payload", {}) if result.get("status") == "success" else {}

        if new_post and "draft_en" in new_post:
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

    pending = context.user_data.pop("pending_route", None)
    route = pending if pending else _detect_route(user_text)

    # ── Orchestrator directives ──────────────────────────────────────────────
    if route == "orchestrator":
        first_word = user_text.strip().split()[0].lower()
        text_lower = user_text.lower()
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
                result = await call_agent("x", {"action": "start"})
            elif "stop" in lower:
                result = await call_agent("x", {"action": "stop"})
            elif "calendar" in lower:
                result = await call_agent("x", {"action": "calendar"})
            else:
                result = await call_agent("x", {"action": "post_now"})
            if result["status"] == "success":
                payload_data = result["payload"]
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
            result = await call_agent("linkedin", {"action": "post", "topic": user_text, "history": history})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                logging.warning(f"linkedin_agent error: {result['payload']}")

        elif route == "instagram":
            result = await call_agent("instagram", {"action": "brief", "topic": user_text, "history": history})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                logging.warning(f"instagram_agent error: {result['payload']}")

        elif route == "crypto":
            lower = user_text.lower()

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
                payload = {"action": "start"}
            elif "stop" in lower and "trading" in lower:
                payload = {"action": "stop"}
            elif "open order" in lower or "pending order" in lower or "ordens abertas" in lower:
                payload = {"action": "open_orders"}
            elif any(w in lower for w in (
                "portfolio history", "histórico portfolio", "equity",
                "equity curve", "patrimônio", "evolução", "crescimento",
                "snapshot", "portfolio snapshot",
            )):
                payload = {"action": "portfolio_history", "limit": 10}
            elif any(w in lower for w in (
                "position", "positions", "posição", "posições",
                "cost basis", "avg cost", "custo médio", "preço médio",
                "p&l", "pnl", "ganho", "perda",
            )):
                payload = {"action": "positions"}
            elif "trade history" in lower or "historico" in lower or "últimas trades" in lower or "last trades" in lower:
                payload = {"action": "trade_history"}
            elif any(w in lower for w in (
                "resumo", "últimas operações", "últimas trades",
                "last operations", "last trades", "operações", "on-demand",
            )) or ("report" in lower and "daily" not in lower):
                payload = {"action": "report", "limit": 10}
            elif "daily report" in lower or ("report" in lower and "daily" in lower):
                payload = {"action": "daily_report"}
            elif "scan" in lower or ("arb" in lower and "arbitrage" not in lower) or "arbitrage" in lower:
                payload = {"action": "scan"}
            elif any(w in lower for w in ("token whitelist", "token list", "tradable tokens", "whitelist")):
                payload = {"action": "tokens"}
            elif re.search(r'\b(add|adicionar)\s+token\b', lower):
                m = re.search(r'\b(add|adicionar)\s+token\s+([A-Za-z0-9]+)', lower)
                token = m.group(2).upper() if m else ""
                payload = {"action": "add_token", "token": token}
            elif re.search(r'\b(remove|remover|delete|del)\s+token\b', lower):
                m = re.search(r'\b(remove|remover|delete|del)\s+token\s+([A-Za-z0-9]+)', lower)
                token = m.group(2).upper() if m else ""
                payload = {"action": "remove_token", "token": token}
            elif is_balance_question:
                payload = {"action": "query_balance", "question": user_text}
            elif "balance" in lower or "portfolio" in lower:
                payload = {"action": "balances"}
            else:
                payload = {"action": "status"}

            result = await call_agent("crypto", payload)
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
            result = await call_agent("research", {"action": action})
            if result["status"] == "success":
                reply, model_used = result["payload"], "claude"
            else:
                reply = f"❌ Research Engine error: {result['payload'].get('error','unknown')}"
                model_used = "claude"

        elif route == "visual":
            lower = user_text.lower()
            platform = context.user_data.pop("visual_platform", None)
            if not platform:
                if "linkedin" in lower:
                    platform = "linkedin"
                elif any(p in lower for p in ("instagram", "insta")):
                    platform = "instagram"
                else:
                    platform = "x"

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

            result = await call_agent("visual", {
                "action":       "generate",
                "platform":     platform,
                "content_type": content_type,
                "concept":      user_text,
            })
            if result["status"] == "success":
                data = result["payload"]
                if isinstance(data, dict) and "image_path" in data:
                    brief_text = f"🎨 *Visual Content Architect*\n\n{data['brief']}"
                    for i in range(0, len(brief_text), 4096):
                        await update.message.reply_text(brief_text[i:i+4096], parse_mode="Markdown")
                    with open(data["image_path"], "rb") as img:
                        await update.message.reply_photo(
                            photo=img,
                            caption=f"🖼 {data['platform']} — {data['size']}",
                        )
                    reply = None
                    model_used = "claude"
                else:
                    reply, model_used = str(data), "claude"
            else:
                reply = f"❌ Visual agent error: {result['payload'].get('error', 'unknown')}"
                model_used = "claude"

        elif route == "brand_image":
            lower = user_text.lower()

            if any(w in lower for w in ("transfero", "nextleap", "brz")):
                brand = "transfero"
            elif any(w in lower for w in ("changing lives", "changing_lives", "instituto")):
                brand = "changing_lives"
            elif any(w in lower for w in ("lumi", "projeto lumi")):
                brand = "lumi"
            else:
                brand = "marlyson"

            if any(w in lower for w in ("linkedin", "li")):
                platform = "linkedin"
            elif any(w in lower for w in ("instagram", "insta", "ig")):
                platform = "instagram"
            else:
                platform = "x"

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
                result = await call_agent("brand_image", {"action": "status"})
                reply, model_used = result["payload"], "claude"
            elif any(w in lower for w in ("histórico", "history", "últimas imagens")):
                result = await call_agent("brand_image", {"action": "history", "brand": brand})
                reply, model_used = result["payload"], "claude"
            elif any(w in lower for w in ("prompt only", "só o prompt", "brief only")):
                result = await call_agent("brand_image", {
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
                await update.message.reply_text(
                    f"🖼 Gerando imagem de marca...\n"
                    f"_Brand:_ `{brand}` · _Platform:_ `{platform}` · _Provider:_ `{provider}`",
                    parse_mode="Markdown",
                )
                result = await call_agent("brand_image", {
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

    if reply is None and route in ("visual", "x", "brand_image"):
        return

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
        InlineKeyboardButton("🕹 Schedulers",        callback_data="menu:schedulers"),
        InlineKeyboardButton("📋 List agents",       callback_data="cmd:list"),
    ],
])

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

MENU_SCHEDULERS = InlineKeyboardMarkup([
    [InlineKeyboardButton("📊 Status de todos",         callback_data="cmd:sched_status_all")],
    [
        InlineKeyboardButton("🐦 X: ▶️ Start",          callback_data="cmd:sched_x_start"),
        InlineKeyboardButton("🐦 X: ⏹ Stop",           callback_data="cmd:sched_x_stop"),
        InlineKeyboardButton("🐦 X: 📊 Status",         callback_data="cmd:sched_x_status"),
    ],
    [
        InlineKeyboardButton("🤖 Crypto: ▶️ Start",     callback_data="cmd:sched_crypto_start"),
        InlineKeyboardButton("🤖 Crypto: ⏹ Stop",      callback_data="cmd:sched_crypto_stop"),
        InlineKeyboardButton("🤖 Crypto: 📊 Status",    callback_data="cmd:sched_crypto_status"),
    ],
    [
        InlineKeyboardButton("🧠 Research: ▶️ Start",   callback_data="cmd:sched_research_start"),
        InlineKeyboardButton("🧠 Research: ⏹ Stop",    callback_data="cmd:sched_research_stop"),
        InlineKeyboardButton("🧠 Research: 📊 Status",  callback_data="cmd:sched_research_status"),
    ],
    [BACK_BTN],
])

SUBMENUS: dict = {
    "research":    ("🧠 *Research Engine*\n_Unified thought-leadership intelligence · X deep monitor_", MENU_RESEARCH),
    "x":           ("🐦 *X Agent*\n_Calendar posting · scheduler_",                         MENU_X),
    "linkedin":    ("💼 *LinkedIn Agent*\n_On-demand post generation_",                    MENU_LINKEDIN),
    "instagram":   ("📸 *Instagram Agent*\n_On-demand brief generation_",                 MENU_INSTAGRAM),
    "visual":      ("🎨 *Visual Agent*\n_DALL·E 3 HD images for each platform_",          MENU_VISUAL),
    "brand_image": ("🖼 *Brand Image Agent*\n_DALL·E 3 · Gemini · Grok · identidade de marca_", MENU_BRAND_IMAGE),
    "crypto":      ("🤖 *Crypto Agent*\n_Trading · balances · reports · positions_",      MENU_CRYPTO),
    "schedulers":  ("🕹 *Scheduler Control*\n_Ative ou desative schedulers individualmente_", MENU_SCHEDULERS),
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
    await query.answer()

    data = query.data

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
        await query.message.reply_text("📰 What topic should I summarise? (send a message)")
        context.user_data["pending_route"] = "news"

    elif data == "cmd:linkedin":
        await query.message.reply_text("💼 What's the topic for the LinkedIn post? (send a message)")
        context.user_data["pending_route"] = "linkedin"

    elif data == "cmd:instagram":
        await query.message.reply_text("📸 What's the topic for the Instagram brief? (send a message)")
        context.user_data["pending_route"] = "instagram"

    # ── Scheduler control ─────────────────────────────────────────────────────
    elif data == "cmd:sched_status_all":
        statuses = await get_all_scheduler_status()
        icons = {"running": "✅", "stopped": "⏹", "offline": "🔴", "unknown": "❓"}
        lines = [f"{icons.get(v, '❓')} *{k.upper()}*: {v}" for k, v in statuses.items()]
        text = "🕹 *Scheduler Status*\n\n" + "\n".join(lines)
        text += "\n\n_Agenda scheduler (gateway): sempre ativa — dispara às 8h BRT_"
        await query.message.reply_text(text, parse_mode="Markdown")

    elif data.startswith("cmd:sched_"):
        # Parse: cmd:sched_{agent}_{action}
        parts = data.replace("cmd:sched_", "").rsplit("_", 1)
        if len(parts) == 2:
            agent_name, sched_action = parts
            result = await call_scheduler_http(agent_name, sched_action)
            if "error" in result:
                await query.message.reply_text(f"❌ {result['error']}")
            else:
                status = result.get("status") or result.get("scheduler_running")
                await query.message.reply_text(
                    f"🕹 *{agent_name.upper()} scheduler*: `{status}`",
                    parse_mode="Markdown",
                )

    # ── Research Engine ───────────────────────────────────────────────────────
    elif data == "cmd:re_research":
        await query.message.reply_text(
            "🧠 Running full intelligence cycle across X · LinkedIn · Instagram…\n"
            "_This takes 1–2 minutes — PDF + content drafts incoming._",
            parse_mode="Markdown",
        )
        result = await call_agent("research", {"action": "research"})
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
        result = await call_agent("research", {"action": "x_monitor"})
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
        comment = entry["comment"]
        handle  = entry["handle"]
        leader  = entry["leader"]
        await query.message.reply_text(
            f"✅ *Comment ready to post* on {leader} ({handle}):\n\n"
            f"`{comment}`\n\n"
            f"_Copy the text above and reply to their post on X._",
            parse_mode="Markdown",
        )

    elif data.startswith("cm_skip:"):
        token = data.split(":", 1)[1]
        pending_comments.pop(token, None)
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.answer("Skipped ✓", show_alert=False)

    elif data == "cmd:re_start":
        result = await call_agent("research", {"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_stop":
        result = await call_agent("research", {"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_status":
        result = await call_agent("research", {"action": "status"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:re_x_post":
        await query.message.reply_text("🐦 Drafting X post from latest intelligence…")
        result = await call_agent("research", {"action": "x_post"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data == "cmd:re_li_post":
        await query.message.reply_text("💼 Drafting LinkedIn post from latest intelligence…")
        result = await call_agent("research", {"action": "linkedin_post"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data == "cmd:re_ig_brief":
        await query.message.reply_text("📸 Drafting Instagram brief from latest intelligence…")
        result = await call_agent("research", {"action": "instagram_brief"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    elif data in ("cmd:re_stats_week", "cmd:re_stats_month", "cmd:re_stats_year"):
        period = data.split("_")[-1]
        result = await call_agent("research", {"action": "stats", "period": period})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i:i+4096], parse_mode="Markdown")

    # ── X agent ───────────────────────────────────────────────────────────────
    elif data == "cmd:x_start":
        result = await call_agent("x", {"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:x_stop":
        result = await call_agent("x", {"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:x_post_now":
        await query.message.reply_text("📝 Gerando post do dia…")
        result = await call_agent("x", {"action": "generate_daily"})
        payload = result.get("payload", {}) if result.get("status") == "success" else {}

        if isinstance(payload, dict) and "draft_en" in payload:
            await _send_x_text_approval(query.message, payload)
        elif isinstance(payload, dict) and "error" in payload:
            await query.message.reply_text(f"❌ {payload['error']}")
        elif isinstance(payload, str):
            await query.message.reply_text(payload, parse_mode="Markdown")
        else:
            result2 = await call_agent("x", {"action": "post_now"})
            staged  = result2.get("payload", {})
            if isinstance(staged, dict) and "error" not in staged:
                await _stage_x_post_for_approval(query.message, staged)
            else:
                await query.message.reply_text(f"❌ {staged}", parse_mode="Markdown")

    elif data == "cmd:x_calendar":
        result = await call_agent("x", {"action": "calendar"})
        payload = result["payload"] if result["status"] == "success" else f"❌ {result['payload'].get('error','unknown')}"
        for i in range(0, len(str(payload)), 4096):
            await query.message.reply_text(str(payload)[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:x_reset_calendar":
        result = await call_agent("x", {"action": "reset_calendar"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    # ── X approval flow — Etapa 1: Texto ─────────────────────────────────────
    elif data.startswith("xt_approve:"):
        token     = data.split(":", 1)[1]
        post_data = pending_posts.get(token)

        if not post_data:
            await query.message.reply_text("⚠️ Aprovação expirada ou já processada.")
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
                update_x_post(post_id, status="pending_image", text_approved_at=now_iso)
            except Exception:
                pass

        pending_posts[token]["stage"] = "image"
        await query.message.reply_text("✅ Texto aprovado! Gerando imagem…")

        image_prompt = post_data.get("image_prompt", "")
        theme        = post_data.get("theme", "")

        img_result = await call_agent("x", {
            "action":       "generate_image",
            "post_id":      post_id,
            "image_prompt": image_prompt,
            "theme":        theme,
        }) if post_id else {}
        image_path = img_result.get("payload") if isinstance(img_result.get("payload"), str) else None

        pending_posts[token]["image_path"] = image_path
        await _send_x_image_approval(query.message, token, image_path)

    elif data.startswith("xt_rewrite:"):
        token = data.split(":", 1)[1]

        if token not in pending_posts:
            await query.message.reply_text("⚠️ Aprovação expirada.")
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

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
        pending_posts[token] = post_data

    elif data.startswith("xi_regen:"):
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

        result = await call_agent("x", {
            "action":       "generate_image",
            "post_id":      post_id,
            "image_prompt": image_prompt,
            "theme":        theme,
        })
        image_path = result.get("payload") if isinstance(result.get("payload"), str) else None
        pending_posts[token]["image_path"] = image_path
        await _send_x_image_approval(query.message, token, image_path)

    elif data.startswith("xi_cancel:"):
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text(
            "🖼 Imagem descartada. O texto foi aprovado — gere uma nova imagem quando quiser."
        )

    elif data.startswith("x_post_now:"):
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

        result = await call_agent("x", {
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

    # ── X legado (x_approve / x_cancel) ──────────────────────────────────────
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
        result = await call_agent("x", {"action": "post_to_x", **post_data})
        payload = result.get("payload", "")
        if result.get("status") == "success":
            await query.message.reply_text(str(payload), parse_mode="Markdown")
        else:
            await query.message.reply_text(f"❌ {payload}")

    elif data.startswith("x_cancel:"):
        token = data.split(":", 1)[1]
        pending_posts.pop(token, None)
        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await query.message.reply_text("Post cancelado.")

    # ── Agenda — aprovação de posts ───────────────────────────────────────────
    elif data.startswith("agenda_approve:"):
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
        text     = entry.get("draft_text", "")
        platform_icon = {"x": "🐦", "linkedin": "💼", "instagram": "📸"}.get(platform, "📌")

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
        context.user_data["pending_route"]   = "visual"
        context.user_data["visual_platform"] = platform_key

    # ── Brand Image Agent ─────────────────────────────────────────────────────
    elif data.startswith("cmd:bi_"):
        parts = data.replace("cmd:bi_", "").split("_")
        _bi_brand_map = {
            "marlyson":  "marlyson",
            "transfero": "transfero",
            "changing":  "changing_lives",
            "lumi":      "lumi",
        }
        _bi_plat_map = {"x": "x", "li": "linkedin", "ig": "instagram"}

        if data == "cmd:bi_status":
            result = await call_agent("brand_image", {"action": "status"})
            await query.message.reply_text(result["payload"], parse_mode="Markdown")
            return

        if data == "cmd:bi_history":
            result = await call_agent("brand_image", {"action": "history", "limit": 10})
            await query.message.reply_text(result["payload"], parse_mode="Markdown")
            return

        if data == "cmd:bi_changing_lives":
            bi_brand    = "changing_lives"
            bi_platform = "instagram"
        elif data == "cmd:bi_lumi":
            bi_brand    = "lumi"
            bi_platform = "instagram"
        else:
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

    # ── Crypto agent ──────────────────────────────────────────────────────────
    elif data == "cmd:crypto_status":
        result = await call_agent("crypto", {"action": "status"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_balances":
        result = await call_agent("crypto", {"action": "balances"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_start":
        result = await call_agent("crypto", {"action": "start"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_stop":
        result = await call_agent("crypto", {"action": "stop"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_report":
        result = await call_agent("crypto", {"action": "daily_report"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_history":
        result = await call_agent("crypto", {"action": "trade_history", "limit": 10})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_open_orders":
        result = await call_agent("crypto", {"action": "open_orders"})
        await query.message.reply_text(result["payload"], parse_mode="Markdown")

    elif data == "cmd:crypto_on_demand_report":
        result = await call_agent("crypto", {"action": "report", "limit": 10})
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_positions":
        result = await call_agent("crypto", {"action": "positions"})
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_portfolio_history":
        result = await call_agent("crypto", {"action": "portfolio_history", "limit": 10})
        payload = result["payload"]
        for i in range(0, len(payload), 4096):
            await query.message.reply_text(payload[i : i + 4096], parse_mode="Markdown")

    elif data == "cmd:crypto_tokens":
        result = await call_agent("crypto", {"action": "tokens"})
        payload = result["payload"]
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

    # ── Scheduler startup — ALL DISABLED ──────────────────────────────────────
    # Schedulers (crypto, x, research) start DISABLED.
    # Activate individually via the 🕹 Schedulers menu in Telegram.
    #
    # To activate a scheduler, tap: 🕹 Schedulers → [Agent] → ▶️ Start
    # This calls POST http://localhost:{port}/scheduler/start on the agent server.
    #
    # The daily agenda scheduler (gateway-side) is always active:
    _start_daily_agenda_scheduler(token)

    print("🤖 Gateway running — ALL agent schedulers DISABLED at startup")
    print("📡 Listening for Telegram messages...")
    print("📋 Daily agenda scheduler active — fires at 8h BRT (11h UTC)")
    print("🕹  To activate schedulers: open Telegram → /start → 🕹 Schedulers")
    app.run_polling()


if __name__ == "__main__":
    main()
