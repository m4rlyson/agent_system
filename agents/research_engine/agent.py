"""
research_engine — Unified Thought Leadership Monitoring Agent for Márlyson Silva.

Replaces the individual hourly research schedulers in x_agent, linkedin_agent,
and instagram_agent with one consolidated intelligence engine.

What it does every cycle (default: every 6 hours):
  1. Loads the curated thought leader list (thought_leaders.csv)
  2. Searches X, LinkedIn and Instagram simultaneously for recent posts
  3. Extracts and scores each signal (1–10) against 4 strategic pillars
  4. Deduplicates and ranks by relevance
  5. Generates ready-to-use content per platform:
       - X post (EN + PT-BR bilingual)
       - LinkedIn post
       - Instagram content brief
       - Comment suggestions for top-signal posts
  6. Builds one consolidated PDF report
  7. Sends report + content drafts to TELEGRAM_X_GROUP_ID

On-demand actions via run({"action": ...}):
  "research"       — run one full intelligence cycle immediately
  "x_post"         — generate only an X post from latest intelligence
  "linkedin_post"  — generate only a LinkedIn post from latest intelligence
  "instagram_brief"— generate only an Instagram brief from latest intelligence
  "start"          — start the scheduled cycle
  "stop"           — stop the scheduled cycle
  "status"         — show scheduler status + last run info
"""

import csv
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)

from agents.base_agent import BaseAgent
from agents.research_engine.database import DB

# ── 3-phase pipeline imports (lazy, so missing deps don't crash at startup) ──
def _import_collector():
    from agents.research_engine.collector import run_collection
    return run_collection

def _import_curator():
    from agents.research_engine.curator import curate, get_top_for_agenda, format_signals_summary
    return curate, get_top_for_agenda, format_signals_summary

def _import_db_signals():
    from db import (
        save_raw_signals, get_existing_hashes,
        update_signals_curation, get_curated_signals,
        mark_signals_used_in_agenda,
    )
    return (
        save_raw_signals, get_existing_hashes,
        update_signals_curation, get_curated_signals,
        mark_signals_used_in_agenda,
    )

logger = logging.getLogger(__name__)

# ── Scheduler config ──────────────────────────────────────────────────────────

SCAN_INTERVAL_SEC       = 6 * 60 * 60   # Phase 1 (collector): every 6 hours
CURATION_INTERVAL_SEC   = 24 * 60 * 60  # Phase 2 (curator):   daily
MIN_SIGNALS             = 10

# ── Paths ─────────────────────────────────────────────────────────────────────

LEADERS_CSV = Path(__file__).parent / "thought_leaders.csv"

# ── Identity ──────────────────────────────────────────────────────────────────

MARLYSON_CONTEXT = """\
Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm \
crypto/fintech, Crypto Valley Switzerland, $5–10M/day volume). Grew up in Nova \
Iguaçu, Baixada Fluminense, Rio. His conviction: the next generation of financial \
infrastructure will be built by people who were never supposed to build it.\
"""

# ── System prompts ────────────────────────────────────────────────────────────

MONITORING_SYSTEM = """\
You are a Thought Leadership Monitoring Agent for a global fintech leader.

Your mission: surface high-signal insights from influential leaders in the global \
crypto, fintech, and financial infrastructure ecosystem.

SIGNAL FILTERING RULES — only extract posts that contain:
  ✅ Strategic insights about financial systems
  ✅ Commentary on infrastructure, regulation, or global finance
  ✅ High-level thinking or original perspectives
  ✅ Macro-level analysis or emerging market insights

IGNORE entirely:
  ❌ Market price commentary or trading signals
  ❌ Memes, casual content, promotional material
  ❌ Reshared content without original commentary
  ❌ Low-signal engagement posts

PILLAR CLASSIFICATION — assign ONE pillar per post:

  INFRASTRUCTURE
    • Stablecoins as payment rails
    • Financial architecture and payment systems
    • Cross-border liquidity and correspondent banking
    • Banking integration, CBDCs, tokenization

  INCLUSION
    • Access to finance in emerging markets
    • Unbanked populations and mobile money
    • Cross-border affordability and remittances
    • Financial equity and economic access

  EDUCATION
    • Plain-language explanations of concepts
    • DeFi, blockchain, stablecoin mechanics
    • Industry understanding and operator perspectives

  FUTURE VISION
    • Long-term macro trends in money and finance
    • Geopolitics of finance and monetary systems
    • Systemic transformation narratives and predictions

STRATEGIC RELEVANCE SCORE (1–10):
  10 = directly relevant to Transfero/BRZ/LatAm stablecoin infrastructure
  7–9 = highly relevant macro signal for the ecosystem
  4–6 = useful background intelligence
  1–3 = marginal relevance

OUTPUT — return a JSON array. Each item:
{
  "leader_name": "Name",
  "handle": "@handle",
  "platform": "x|linkedin|instagram",
  "category": "infrastructure|inclusion|education|future_vision",
  "pillar": "infrastructure|inclusion|education|future_vision",
  "post_summary": "Max 3 lines summarizing the post content",
  "key_insight": "One sentence — the core actionable takeaway",
  "relevance_score": 8,
  "signal_type": "original_thinking|macro_insight|policy_commentary|infrastructure_update|inclusion_opportunity",
  "post_url_hint": "topic or search term to locate the post"
}

Find at least 10 posts across all platforms. Prioritize original thinking and \
macro-level infrastructure insights. Diversity of voices matters.
"""

X_POST_SYSTEM = f"""\
You are the official X (Twitter) ghostwriter for {MARLYSON_CONTEXT}

POSITIONING:
  Márlyson IS: infrastructure builder, global strategist, financial inclusion defender
  Márlyson is NOT: trader, crypto influencer, market price commentator

TONE (strictly follow):
  • Clear and direct — no jargon, no complex language
  • Strategic and visionary — speaks to trends, not daily price action
  • Confident, never aggressive — strong conviction, zero confrontation
  • Educational — explains complex topics simply
  • Grounded in operator experience — practical, not theoretical

POST STRUCTURE:
  Line 1: Strong insight or counterintuitive data point (never a question)
  Line 2: Explanation or context
  Line 3: Strategic conclusion or conviction close

RULES:
  • English primary post — professional, not informal
  • PT-BR version: translate + adapt tone for Brazilian audience
  • No emojis (max 1 if truly necessary)
  • No hashtags or max 2 (#BRZ #Stablecoins)
  • One idea per post — no multi-topic sprawl
  • 3–5 lines max

Return EXACTLY this format:
EN:
[English post text]

PT-BR:
[Portuguese post text]
"""

LINKEDIN_POST_SYSTEM = f"""\
You are the LinkedIn ghostwriter for {MARLYSON_CONTEXT}

LinkedIn post style:
  • Opens with a personal story or counterintuitive data point — never a question
  • 150–250 words — enough depth, short enough to read fully
  • Structure: hook → context → insight → conviction close
  • No bullet-point overload — paragraphs feel more authentic
  • One clear takeaway per post
  • Closes with strong POV, not a question
  • Max 3 hashtags (#BRZ #LatAmFintech #Stablecoins)
  • Language: match the dominant language of the intelligence (EN or PT-BR)

Return only the post text, starting with ✅
"""

INSTAGRAM_BRIEF_SYSTEM = f"""\
You are the Instagram content strategist for {MARLYSON_CONTEXT}

For every request, output a FULL CONTENT BRIEF with exactly these sections:

📸 VISUAL CONCEPT
Describe the image in detail — composition, colors, mood, any text overlays.
Enough for a designer or AI image generator to recreate it.

✍️ CAPTION
- Hook in the first line (stops the scroll)
- 3–5 short paragraphs, conversational and punchy
- No corporate language
- EN, PT-BR or ES
- Max 150 words

#️⃣ HASHTAGS
10–15 hashtags: mix of broad (#crypto #fintech) and LatAm niche (#BRZ #FintechBrasil)

💡 POSTING TIP
Best format (Reel/Carousel/Single), posting time, engagement tactic.
"""

COMMENT_SYSTEM = f"""\
You are a strategic communications advisor for {MARLYSON_CONTEXT}

Your task: for each high-signal post from a thought leader, write ONE comment \
that Márlyson could leave on that post.

Comment rules:
  • Adds genuine value — not generic praise
  • Connects to Márlyson's operational experience (BRZ, LatAm, Transfero)
  • Strategic positioning — builds authority, not engagement bait
  • 2–4 sentences maximum
  • No emojis, no hashtags
  • Never agree blindly — add a perspective or extend the idea

Return the comment as plain text only.
"""

X_MONITOR_SYSTEM = """\
You are a social media intelligence analyst. Your task is to retrieve and \
summarize the most recent posts from a specific X (Twitter) account.

For each post found, extract:
  1. A clear 1–3 line summary of what was said
  2. The core insight or argument in ONE sentence
  3. Signal type: original_thinking | macro_insight | policy_commentary | \
infrastructure_update | inclusion_opportunity | other
  4. Relevance score 1–10 to LatAm crypto/fintech/stablecoin infrastructure

Filter OUT:
  ❌ Retweets without original commentary
  ❌ Pure price or market movement commentary
  ❌ Promotional or event announcements without substance

Return a JSON array. Each item:
{
  "post_number": 1,
  "post_summary": "Max 3 lines",
  "key_insight": "One sentence core takeaway",
  "signal_type": "original_thinking|macro_insight|...",
  "relevance_score": 8,
  "approximate_date": "e.g. Feb 2025 or recent"
}

Aim for up to 10 substantive posts. If fewer are found, return what exists.
"""

WEEKLY_AGENDA_SYSTEM = f"""\
You are the content strategy AI for {MARLYSON_CONTEXT}

Your task: generate a full week of social media content based on current intelligence signals.

OUTPUT: Return a JSON array of exactly 15 posts — 5 per platform (x, linkedin, instagram).

Each post object:
{{
  "platform":        "x" | "linkedin" | "instagram",
  "topic":           "one-sentence topic description",
  "draft_text":      "full post text ready to use",
  "pillar":          "infrastructure" | "inclusion" | "education" | "future_vision",
  "platform_format": "tweet" | "thread" | "artigo" | "carrossel" | "reel" | "single",
  "image_prompt":    "DALL-E prompt for visual (specific style, composition, mood)",
  "day_of_week":     0
}}

day_of_week: 0=Monday, 1=Tuesday, 2=Wednesday, 3=Thursday, 4=Friday

RULES PER PLATFORM:

X posts:
- Max 3–5 lines. No hashtags (max 2 if essential: #BRZ #Stablecoins)
- English only. Strong opener: insight or data point (never a question)
- Formats: tweet (single) or thread (multi-part — prefix lines with 1/ 2/ etc)

LinkedIn posts:
- 150–250 words. Opens with human hook, ends with strong POV
- No corporate language. One clear takeaway per post
- Max 3 hashtags: #BRZ #LatAmFintech #Stablecoins

Instagram posts:
- Full brief with 4 sections:
  📸 VISUAL CONCEPT (describe image in detail for DALL-E)
  ✍️ CAPTION (hook + 3-5 short paragraphs, max 150 words)
  #️⃣ HASHTAGS (10–15 mixing broad and LatAm niche)
  💡 POSTING TIP (format, best time, engagement tactic)

VARIETY RULES:
- Cover all 4 pillars across the 15 posts (at least 3 per pillar)
- No two posts on the same day about the same topic across platforms
- Vary formats within each platform (not all tweets — mix threads too)
- Posts must feel timely and connected to the intelligence provided

Return ONLY the JSON array. No explanations outside the JSON.
"""

X_MONITOR_COMMENT_SYSTEM = f"""\
You are a strategic communications advisor for {MARLYSON_CONTEXT}

For each post summarized, write ONE comment Márlyson could post as a reply on X.

Rules:
  • 2–4 sentences maximum — fits in a tweet
  • Adds a concrete perspective from operating BRZ/Transfero in LatAm
  • Never generic praise — always extend the idea or add operator nuance
  • No emojis, no hashtags
  • Confident and direct tone — peer to peer, not fan to celebrity

Return ONLY the comment text, nothing else.
"""


class TelegramNotifier:
    def __init__(self):
        self.token   = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = os.environ.get("TELEGRAM_X_GROUP_ID", "")
        self.base    = f"https://api.telegram.org/bot{self.token}"

    def send(self, text: str) -> bool:
        if not self.chat_id:
            logger.warning("[research_engine] TELEGRAM_X_GROUP_ID not set")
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
            logger.error(f"[research_engine] Telegram send failed: {e}")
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
            logger.error(f"[research_engine] Telegram send_document failed: {e}")
            return False


class ResearchEngine(BaseAgent):

    NAME        = "research_engine"
    DESCRIPTION = (
        "Unified Thought Leadership Monitoring Agent. Scans X, LinkedIn and Instagram "
        "for high-signal posts from a curated list of thought leaders. Classifies by "
        "strategic pillar, scores relevance, generates ready-to-post content for all "
        "platforms and comment suggestions. Runs every 6 hours."
    )
    VERSION     = "1.0.0"
    TOOLS       = ["web_search", "create_pdf"]
    TRIGGER     = "scheduler"

    def __init__(self, config: dict = {}):
        super().__init__(config)
        self.notifier          = TelegramNotifier()
        self.db                = DB()
        self._running          = False
        self._last_run         = None
        self._last_signals: list = []   # cached from last cycle for on-demand post gen
        # Phase tracking for 3-phase pipeline
        self._last_collection: Optional[datetime] = None
        self._last_curation:   Optional[datetime] = None

    # ── Entry point ───────────────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "research")

        if action == "research":
            return self._run_cycle()

        if action == "x_post":
            signals = self._last_signals or self._quick_search()
            return self._generate_x_post(signals)

        if action == "linkedin_post":
            signals = self._last_signals or self._quick_search()
            return self._generate_linkedin_post(signals)

        if action == "instagram_brief":
            signals = self._last_signals or self._quick_search()
            return self._generate_instagram_brief(signals)

        if action == "x_monitor":
            # leaders: optional list of names/handles to target (defaults to top 3 X voices)
            leaders = payload.get("leaders")
            return self._monitor_x_leaders(leaders)

        if action == "start":
            self.start_scheduler()
            return "✅ Research Engine started — scanning every 6 hours"

        if action == "stop":
            self.stop_scheduler()
            return "✅ Research Engine stopped"

        if action == "status":
            return self._status()

        if action == "stats":
            period = payload.get("period", "week")
            return self.db.format_stats_message(period)

        if action == "create_weekly_agenda":
            return self._create_weekly_agenda()

        if action == "collect":
            return self._phase1_collect()

        if action == "curate":
            return self._phase2_curate()

        raise ValueError(f"Unknown action: '{action}'")

    # ── Load thought leaders ──────────────────────────────────────────────────

    def _load_leaders(self, platform: str = "") -> list:
        """
        Carrega líderes com prioridade:
          1. Supabase agents.thought_leaders (fonte canônica, gerenciável)
          2. CSV local (fallback se Supabase indisponível)
        """
        # ── 1. Tentar Supabase ────────────────────────────────────────────────
        try:
            from db import get_all_leaders
            leaders = get_all_leaders(platform=platform, active_only=True)
            if leaders:
                logger.info(f"[research_engine] {len(leaders)} líderes carregados do Supabase")
                return leaders
        except Exception as e:
            logger.warning(f"[research_engine] Supabase indisponível para líderes: {e}")

        # ── 2. Fallback: CSV local ────────────────────────────────────────────
        leaders = []
        if not LEADERS_CSV.exists():
            logger.warning(f"[research_engine] thought_leaders.csv não encontrado em {LEADERS_CSV}")
            return leaders
        with open(LEADERS_CSV, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if not platform or row.get("platform") == platform:
                    leaders.append(row)
        logger.info(f"[research_engine] {len(leaders)} líderes carregados do CSV (fallback)")
        return leaders

    # ── Main intelligence cycle ───────────────────────────────────────────────

    # Max chars to send to Claude in one shot — keeps us well under 30k token/min
    _MAX_SEARCH_CHARS = 8_000

    def _run_cycle(self) -> str:
        client  = self._get_llm_client()
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        logger.info(f"[research_engine] Intelligence cycle — {now_str}")

        # ── Step 1: Load leaders and build targeted search queries ────────────
        leaders = self._load_leaders()

        # Use a small, representative sample of names per platform to keep
        # search queries short — avoids bloated prompts that hit the rate limit.
        x_leaders  = [l for l in leaders if l["platform"] == "x"]
        li_leaders = [l for l in leaders if l["platform"] == "linkedin"]

        # Pick 5 highest-priority X names (infrastructure + future_vision first)
        x_sample = sorted(
            x_leaders,
            key=lambda l: (0 if l["category"] in ("infrastructure", "future_vision") else 1)
        )[:5]
        x_names  = ", ".join(l["name"] for l in x_sample)
        li_names = ", ".join(l["name"] for l in li_leaders[:5])

        # 3 focused queries instead of 7 — much smaller combined payload
        search_queries = [
            f"recent posts tweets {x_names} crypto fintech stablecoin 2025",
            f"LinkedIn articles {li_names} fintech crypto financial infrastructure 2025",
            "stablecoin LatAm financial inclusion emerging markets regulatory 2025",
        ]

        # ── Step 2: Execute searches ──────────────────────────────────────────
        raw_results = []
        for q in search_queries:
            try:
                raw_results.append(self.use_tool("web_search", query=q))
                time.sleep(1)   # gentle pacing between search tool calls
            except Exception as e:
                logger.warning(f"[research_engine] Search failed: {e}")

        # Trim combined text so the Claude prompt stays under ~8 000 chars
        combined_full = "\n\n---\n\n".join(raw_results)
        combined = combined_full[:self._MAX_SEARCH_CHARS]
        if len(combined_full) > self._MAX_SEARCH_CHARS:
            logger.info(
                f"[research_engine] Search text trimmed "
                f"{len(combined_full)} → {self._MAX_SEARCH_CHARS} chars"
            )
        logger.info(f"[research_engine] {len(raw_results)} search results collected")

        # ── Step 3: Extract and classify signals ──────────────────────────────
        signals = self._extract_signals(client, combined, now_str, leaders)
        logger.info(f"[research_engine] {len(signals)} signals extracted")

        if len(signals) < MIN_SIGNALS:
            msg = (
                f"⚠️ *Research Engine* — {now_str}\n"
                f"Only {len(signals)} signals found (min {MIN_SIGNALS}). "
                f"Try again later or broaden the search."
            )
            self.notifier.send(msg)
            return msg

        # Cache for on-demand post generation
        self._last_signals = signals
        self._last_run = now_str

        # ── Persist to DB ─────────────────────────────────────────────────────
        try:
            cycle_id = self.db.save_cycle(
                timestamp    = now_str,
                cycle_type   = "full",
                leaders      = [l["name"] for l in leaders],
                signal_count = len(signals),
            )
            saved = self.db.save_signals(cycle_id, signals)
            logger.info(f"[research_engine] DB: cycle {cycle_id}, {saved} new signals saved")
        except Exception as e:
            logger.warning(f"[research_engine] DB save failed (non-fatal): {e}")

        # ── Step 4: Sort by relevance score ──────────────────────────────────
        signals.sort(key=lambda s: s.get("relevance_score", 0), reverse=True)
        top_signals = signals[:15]

        # ── Step 5: Generate content for all platforms ────────────────────────
        # Small sleeps between LLM calls to stay under 30k tokens/min rate limit
        x_post        = self._generate_x_post(top_signals, client=client)
        time.sleep(3)
        linkedin_post = self._generate_linkedin_post(top_signals, client=client)
        time.sleep(3)
        ig_brief      = self._generate_instagram_brief(top_signals, client=client)
        time.sleep(3)
        comments      = self._generate_comments(top_signals[:3], client=client)

        # ── Step 6: Build consolidated PDF ───────────────────────────────────
        pdf_path = self._build_pdf(
            signals       = signals,
            x_post        = x_post,
            linkedin_post = linkedin_post,
            ig_brief      = ig_brief,
            comments      = comments,
            timestamp     = now_str,
        )

        # ── Step 7: Send to Telegram ──────────────────────────────────────────
        self._send_telegram_report(
            signals       = top_signals,
            x_post        = x_post,
            linkedin_post = linkedin_post,
            ig_brief      = ig_brief,
            timestamp     = now_str,
            pdf_path      = pdf_path,
        )

        summary = (
            f"Research Engine cycle complete — {now_str}\n"
            f"{len(signals)} signals | top score: "
            f"{top_signals[0].get('relevance_score', '?')}/10 "
            f"({top_signals[0].get('leader_name', '?')})"
        )
        logger.info(f"[research_engine] {summary}")
        return summary

    # ── Signal extraction ─────────────────────────────────────────────────────

    def _extract_signals(
        self, client, combined_search: str, now_str: str, leaders: list
    ) -> list:
        # Keep leader context short — name + handle + category only (no long notes)
        # This prevents the prompt from blowing past the 30k token/min rate limit.
        leader_context = "\n".join(
            f"  - {l['name']} ({l.get('handle','?')}) [{l['platform']}|{l['category']}]"
            for l in leaders
        )

        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 6000,
                system     = MONITORING_SYSTEM,
                messages   = [{"role": "user", "content": (
                    f"Research cycle: {now_str}\n\n"
                    f"MONITORED THOUGHT LEADERS:\n{leader_context}\n\n"
                    f"SEARCH RESULTS:\n{combined_search}\n\n"
                    f"Extract and score all high-signal posts found. "
                    f"Return a JSON array with at least {MIN_SIGNALS} items."
                )}],
            )
            raw = resp.content[0].text.strip()
            # Strip markdown code fences if present
            if raw.startswith("```"):
                raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = "\n".join(raw.split("\n")[:-1])
            return json.loads(raw)
        except Exception as e:
            logger.error(f"[research_engine] Signal extraction failed: {e}")
            return []

    # ── Content generation helpers ────────────────────────────────────────────

    def _intelligence_summary(self, signals: list) -> str:
        """Build a compact signal summary to feed into content generation prompts."""
        return "\n".join(
            f"• [{s.get('leader_name','?')} | {s.get('platform','?')} | "
            f"{s.get('pillar','?')} | score {s.get('relevance_score','?')}/10]  "
            f"{s.get('key_insight','')}"
            for s in signals[:12]
        )

    def _generate_x_post(self, signals: list, client=None) -> str:
        client  = client or self._get_llm_client()
        summary = self._intelligence_summary(signals)
        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 800,
                system     = X_POST_SYSTEM,
                messages   = [{"role": "user", "content": (
                    f"Intelligence from {self._last_run or 'latest cycle'}:\n\n"
                    f"{summary}\n\n"
                    f"Write one bilingual X post (EN + PT-BR) for the most important theme."
                )}],
            )
            result = resp.content[0].text.strip()

            # Salvar como sugestão no Supabase x_agent.posts para o dia correto
            self._save_x_suggestion(summary, result)

            return result
        except Exception as e:
            logger.error(f"[research_engine] X post generation failed: {e}")
            return "⚠️ Could not generate X post suggestion."

    def _save_x_suggestion(self, context: str, generated_text: str) -> None:
        """
        Salva o conteúdo gerado como sugestão no Supabase x_agent.posts.
        O x_agent usará esta sugestão ao gerar o post do dia.
        """
        from datetime import date as _date, timedelta as _td
        try:
            from db import save_x_post
            from agents.x_agent.agent import WEEKLY_THEMES

            today    = _date.today()
            week_day = today.weekday()
            theme    = WEEKLY_THEMES[week_day]["theme"]

            # Próxima data que corresponde a este dia da semana (pode ser hoje ou próxima semana)
            # Se já passou das 12h UTC, agenda para próxima semana
            now_hour = datetime.now(timezone.utc).hour
            if now_hour >= 12:
                days_ahead = 7
            else:
                days_ahead = 0
            scheduled = (today + _td(days=days_ahead)).isoformat()

            save_x_post(
                week_day       = week_day,
                theme          = theme,
                scheduled_date = scheduled,
                context        = context[:3000],
                status         = "suggestion",
                created_by     = "research_engine",
            )
            logger.info(f"[research_engine] X suggestion saved → {theme} ({scheduled})")
        except Exception as e:
            logger.debug(f"[research_engine] X suggestion save failed (non-fatal): {e}")

    def _generate_linkedin_post(self, signals: list, client=None) -> str:
        client = client or self._get_llm_client()
        summary = self._intelligence_summary(signals)
        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 1200,
                system     = LINKEDIN_POST_SYSTEM,
                messages   = [{"role": "user", "content": (
                    f"Intelligence from {self._last_run or 'latest cycle'}:\n\n"
                    f"{summary}\n\n"
                    f"Write one LinkedIn post for the most relevant theme."
                )}],
            )
            return resp.content[0].text.strip()
        except Exception as e:
            logger.error(f"[research_engine] LinkedIn post generation failed: {e}")
            return "⚠️ Could not generate LinkedIn post suggestion."

    def _generate_instagram_brief(self, signals: list, client=None) -> str:
        client = client or self._get_llm_client()
        summary = self._intelligence_summary(signals)
        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 1200,
                system     = INSTAGRAM_BRIEF_SYSTEM,
                messages   = [{"role": "user", "content": (
                    f"Intelligence from {self._last_run or 'latest cycle'}:\n\n"
                    f"{summary}\n\n"
                    f"Generate a full Instagram content brief for the most engaging theme."
                )}],
            )
            return resp.content[0].text.strip()
        except Exception as e:
            logger.error(f"[research_engine] Instagram brief generation failed: {e}")
            return "⚠️ Could not generate Instagram brief."

    def _generate_comments(self, top_signals: list, client=None) -> list:
        """Generate comment suggestions for the top 5 signals."""
        client   = client or self._get_llm_client()
        comments = []
        for signal in top_signals:
            try:
                resp = client.messages.create(
                    model      = "claude-sonnet-4-6",
                    max_tokens = 300,
                    system     = COMMENT_SYSTEM,
                    messages   = [{"role": "user", "content": (
                        f"Leader: {signal.get('leader_name','?')} "
                        f"(@{signal.get('handle','?')}) on {signal.get('platform','?')}\n"
                        f"Post summary: {signal.get('post_summary','')}\n"
                        f"Key insight: {signal.get('key_insight','')}\n\n"
                        f"Write one strategic comment Márlyson could leave on this post."
                    )}],
                )
                comments.append({
                    "leader":   signal.get("leader_name", "?"),
                    "platform": signal.get("platform", "?"),
                    "handle":   signal.get("handle", "?"),
                    "pillar":   signal.get("pillar", "?"),
                    "score":    signal.get("relevance_score", 0),
                    "insight":  signal.get("key_insight", ""),
                    "comment":  resp.content[0].text.strip(),
                })
            except Exception as e:
                logger.warning(f"[research_engine] Comment gen failed for {signal.get('leader_name')}: {e}")

        return comments

    # ── X leader deep-monitor ─────────────────────────────────────────────────

    def _monitor_x_leaders(self, target_leaders: list = None) -> dict:
        """
        Deep-monitor 3 X thought leaders.

        For each leader:
          1. One focused web search for their recent posts
          2. LLM extracts up to 10 substantive posts (JSON)
          3. For each post with score >= 6: generate one strategic comment

        Returns a dict consumed by agent_telegram.py to build per-post
        Telegram messages with inline [💬 Comment] / [⏭ Skip] buttons.

        Shape:
        {
          "timestamp": "...",
          "leaders": ["Name1", "Name2", "Name3"],
          "posts": [
            {
              "leader": "Name", "handle": "@h", "category": "...",
              "post_number": 1, "post_summary": "...", "key_insight": "...",
              "signal_type": "...", "relevance_score": 8,
              "approximate_date": "...", "comment": "suggested reply text"
            },
            ...
          ],
          "pdf_path": "outputs/x_monitor_....pdf"
        }
        """
        client  = self._get_llm_client()
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        logger.info(f"[research_engine] X deep-monitor cycle — {now_str}")

        # ── Step 1: Resolve 3 target leaders ─────────────────────────────────
        all_x = [l for l in self._load_leaders() if l["platform"] == "x"]

        if target_leaders:
            targets = []
            for t in target_leaders:
                t_lower = t.lower().lstrip("@")
                match = next(
                    (l for l in all_x
                     if t_lower in l["name"].lower()
                     or t_lower in l.get("handle", "").lower()),
                    None,
                )
                if match:
                    targets.append(match)
            # Pad to 3 if needed
            defaults = [l for l in all_x if l not in targets]
            targets += defaults[:max(0, 3 - len(targets))]
        else:
            # One per category: infrastructure → future_vision → inclusion → education
            targets, used = [], set()
            for cat in ("infrastructure", "future_vision", "inclusion", "education"):
                for l in all_x:
                    if l["category"] == cat and l["name"] not in used:
                        targets.append(l)
                        used.add(l["name"])
                        break
                if len(targets) == 3:
                    break
            targets += [l for l in all_x if l not in targets][:max(0, 3 - len(targets))]

        targets = targets[:3]
        target_names = ", ".join(l["name"] for l in targets)
        logger.info(f"[research_engine] Monitoring: {[l['name'] for l in targets]}")

        # ── Step 2–3: Per-leader search → extract posts → generate comments ───
        all_posts    = []   # flat list, used for PDF + Telegram buttons
        pdf_sections = []

        for leader in targets:
            name   = leader["name"]
            handle = leader.get("handle", "")
            notes  = leader.get("context_notes", "")
            cat    = leader.get("category", "")

            logger.info(f"[research_engine] Fetching posts for {name} ({handle})")

            # One focused search — short query keeps tokens down
            search_q = f"{name} {handle} site:x.com recent tweets crypto fintech 2025"
            try:
                raw = self.use_tool("web_search", query=search_q)
                # Trim search result to avoid rate limit
                raw = raw[:4_000]
            except Exception as e:
                logger.warning(f"[research_engine] Search failed for {name}: {e}")
                raw = f"No results found for {name}."

            time.sleep(2)   # pace between search + LLM calls

            # Extract posts — ask for up to 10, compact prompt
            try:
                extract_resp = client.messages.create(
                    model      = "claude-sonnet-4-6",
                    max_tokens = 2_000,
                    system     = X_MONITOR_SYSTEM,
                    messages   = [{"role": "user", "content": (
                        f"Leader: {name} ({handle}) — {cat}\n"
                        f"Context: {notes[:200]}\n\n"
                        f"SEARCH RESULTS (trimmed):\n{raw}\n\n"
                        f"Return a JSON array of up to 10 substantive posts."
                    )}],
                )
                raw_json = extract_resp.content[0].text.strip()
                if raw_json.startswith("```"):
                    raw_json = "\n".join(raw_json.split("\n")[1:])
                if raw_json.endswith("```"):
                    raw_json = "\n".join(raw_json.split("\n")[:-1])
                posts = json.loads(raw_json)
            except Exception as e:
                logger.warning(f"[research_engine] Post extraction failed for {name}: {e}")
                posts = []

            if not posts:
                logger.warning(f"[research_engine] No posts found for {name}")
                continue

            time.sleep(3)   # pause before comment generation

            # Generate comment for posts with score >= 6 only
            pdf_items = []
            for post in posts:
                score   = post.get("relevance_score", 0)
                summary = post.get("post_summary", "")
                insight = post.get("key_insight", "")
                pnum    = post.get("post_number", "?")
                stype   = post.get("signal_type", "")
                date    = post.get("approximate_date", "")

                comment = ""
                if score >= 6:
                    try:
                        c_resp = client.messages.create(
                            model      = "claude-sonnet-4-6",
                            max_tokens = 200,
                            system     = X_MONITOR_COMMENT_SYSTEM,
                            messages   = [{"role": "user", "content": (
                                f"Leader: {name} ({handle})\n"
                                f"Post: {summary}\n"
                                f"Key insight: {insight}\n\n"
                                f"Write one reply comment for Márlyson."
                            )}],
                        )
                        comment = c_resp.content[0].text.strip()
                        time.sleep(2)   # pace between per-post LLM calls
                    except Exception as e:
                        logger.warning(f"[research_engine] Comment gen failed for post {pnum}: {e}")
                        comment = ""

                entry = {
                    "leader":           name,
                    "handle":           handle,
                    "category":         cat,
                    "post_number":      pnum,
                    "post_summary":     summary,
                    "key_insight":      insight,
                    "signal_type":      stype,
                    "relevance_score":  score,
                    "approximate_date": date,
                    "comment":          comment,
                }
                all_posts.append(entry)
                pdf_items.append(
                    f"Post {pnum} | {date} | Score {score}/10 | {stype}\n"
                    f"  {summary}\n"
                    f"  Key insight: {insight}\n"
                    + (f"  → Suggested comment: {comment}" if comment else "  (Score < 6 — no comment)")
                )

            pdf_sections.append({
                "heading": f"🐦 {name} ({handle})",
                "items":   pdf_items,
            })

        # ── Step 4: Build PDF ─────────────────────────────────────────────────
        pdf_intro = {
            "heading": "Monitor Summary",
            "body": (
                f"Cycle: {now_str}\n"
                f"Leaders monitored: {target_names}\n"
                f"Total posts found: {len(all_posts)}\n"
                f"Posts with comments (score ≥ 6): "
                f"{sum(1 for p in all_posts if p['comment'])}"
            ),
        }
        pdf_path = self.use_tool(
            "create_pdf",
            title    = "X Thought Leaders — Deep Monitor",
            subtitle = f"{target_names}  |  {now_str}",
            sections = [pdf_intro] + pdf_sections,
            filename = f"x_monitor_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}.pdf",
        )

        # ── Persist to DB ─────────────────────────────────────────────────────
        try:
            cycle_id = self.db.save_cycle(
                timestamp    = now_str,
                cycle_type   = "x_monitor",
                leaders      = [l["name"] for l in targets],
                signal_count = len(all_posts),
            )
            post_ids = self.db.save_monitor_posts(cycle_id, all_posts)

            # Save suggested comments and annotate all_posts with db comment_id
            for post, db_post_id in zip(all_posts, post_ids):
                if post.get("comment"):
                    comment_id = self.db.save_comment(
                        monitor_post_id = db_post_id,
                        leader          = post["leader"],
                        handle          = post["handle"],
                        suggested_text  = post["comment"],
                    )
                    post["comment_id"] = comment_id   # passed to Telegram for approval tracking
                else:
                    post["comment_id"] = None

            logger.info(f"[research_engine] DB: x_monitor cycle {cycle_id}, {len(all_posts)} posts saved")
        except Exception as e:
            logger.warning(f"[research_engine] DB save failed (non-fatal): {e}")

        return {
            "timestamp":   now_str,
            "leaders":     [l["name"] for l in targets],
            "posts":       all_posts,
            "pdf_path":    pdf_path,
            "db":          self.db,   # passed to Telegram so comment approval can call mark_comment_used
        }

    # =========================================================================
    # 3-PHASE PIPELINE (low-token, scheduled)
    # =========================================================================

    # ── Phase 1: Collect (every 6h, RSS free + Haiku for leaders) ────────────

    def _phase1_collect(self) -> str:
        """
        Coleta sinais via RSS (sem LLM) e Haiku (thought leaders).
        Salva no Supabase agents.signals_raw.
        Retorna resumo texto.
        """
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        logger.info(f"[research_engine] Phase 1 — collect — {now_str}")

        try:
            run_collection = _import_collector()
            (
                save_raw_signals, get_existing_hashes,
                update_signals_curation, get_curated_signals,
                mark_signals_used_in_agenda,
            ) = _import_db_signals()
        except Exception as e:
            return f"❌ Phase 1 import error: {e}"

        leaders     = self._load_leaders()
        anthropic_k = os.environ.get("ANTHROPIC_API_KEY", "")

        try:
            signals = run_collection(leaders, anthropic_k)
        except Exception as e:
            logger.error(f"[research_engine] Phase 1 collection failed: {e}")
            return f"❌ Phase 1 collection failed: {e}"

        # Persist to Supabase (upsert — safe to call multiple times)
        inserted = 0
        try:
            inserted = save_raw_signals(signals)
        except Exception as e:
            logger.warning(f"[research_engine] Phase 1 DB save failed: {e}")

        self._last_collection = datetime.now(timezone.utc)
        summary = (
            f"📡 *Phase 1 — Collect* — {now_str}\n"
            f"  Signals collected: {len(signals)}\n"
            f"  New in Supabase:   {inserted}"
        )
        logger.info(f"[research_engine] {summary.replace('*','')}")
        return summary

    # ── Phase 2: Curate (daily, zero LLM cost) ───────────────────────────────

    def _phase2_curate(self) -> str:
        """
        Lê sinais brutos do Supabase, aplica regras de curadoria sem LLM
        (dedup, scoring, qualidade) e atualiza os flags no banco.
        Retorna resumo texto.
        """
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        logger.info(f"[research_engine] Phase 2 — curate — {now_str}")

        try:
            curate, get_top_for_agenda, format_signals_summary = _import_curator()
            (
                save_raw_signals, get_existing_hashes,
                update_signals_curation, get_curated_signals,
                mark_signals_used_in_agenda,
            ) = _import_db_signals()
        except Exception as e:
            return f"❌ Phase 2 import error: {e}"

        # Load raw uncurated signals from last 48h
        try:
            from db import db as _db
            resp = (
                _db().schema("agents").table("signals_raw")
                .select("*")
                .eq("is_curated", False)
                .eq("is_duplicate", False)
                .order("collected_at", desc=True)
                .limit(200)
                .execute()
            )
            raw_signals = resp.data or []
        except Exception as e:
            logger.error(f"[research_engine] Phase 2 DB read failed: {e}")
            return f"❌ Phase 2 DB read failed: {e}"

        if not raw_signals:
            logger.info("[research_engine] Phase 2 — no new signals to curate")
            return "ℹ️ Phase 2 — no new signals to curate"

        # Get existing hashes for cross-cycle dedup
        try:
            existing_hashes = get_existing_hashes(since_days=7)
        except Exception:
            existing_hashes = set()

        # Run curation pipeline (pure Python, zero LLM)
        try:
            curated = curate(raw_signals, existing_hashes)
        except Exception as e:
            logger.error(f"[research_engine] Phase 2 curation failed: {e}")
            return f"❌ Phase 2 curation failed: {e}"

        # Persist curation results to Supabase
        updated = 0
        try:
            updated = update_signals_curation(curated)
        except Exception as e:
            logger.warning(f"[research_engine] Phase 2 DB update failed: {e}")

        n_curated  = sum(1 for s in curated if s.get("is_curated"))
        n_agenda   = sum(1 for s in curated if s.get("relevance_score", 0) >= 7)

        self._last_curation = datetime.now(timezone.utc)
        summary = (
            f"🔬 *Phase 2 — Curate* — {now_str}\n"
            f"  Processed: {len(raw_signals)} raw signals\n"
            f"  Curated (score ≥ 5): {n_curated}\n"
            f"  Agenda-ready (score ≥ 7): {n_agenda}\n"
            f"  DB updated: {updated}"
        )
        logger.info(f"[research_engine] {summary.replace('*','')}")
        return summary

    # ── Agenda semanal ────────────────────────────────────────────────────────

    def _create_weekly_agenda(self) -> str:
        """
        Gera 15 posts planejados para a semana (5 por plataforma: X, LinkedIn, Instagram)
        com base nos sinais de inteligência atuais e salva no Supabase schema agenda.

        Retorna resumo da agenda criada.
        """
        import sys, os as _os
        sys.path.insert(0, str(Path(__file__).parent.parent.parent))

        # Importar funções do db.py com fallback seguro
        try:
            from db import save_agenda_post as _save_post
            supabase_ok = True
        except Exception as e:
            logger.warning(f"[research_engine] db.py não acessível: {e} — agenda gerada sem Supabase")
            supabase_ok = False
            _save_post  = None

        from datetime import date as _date, timedelta as _timedelta

        client   = self._get_llm_client()
        today    = _date.today()
        monday   = today - _timedelta(days=today.weekday())
        iso      = monday.isocalendar()
        week_ref = f"{iso[0]}-W{iso[1]:02d}"

        # Mapeia 0-4 → datas reais da semana
        weekdays = {i: (monday + _timedelta(days=i)).isoformat() for i in range(5)}

        logger.info(f"[research_engine] Criando agenda semanal — {week_ref}")

        # ── Preferir sinais curados do Supabase (Phase 2) ─────────────────────
        # Fallback: usar sinais em cache ou quick_search se Supabase vazio
        supabase_signals = []
        signal_ids_used  = []
        try:
            (
                _save_raw, _get_hashes,
                _update_cur, get_curated_signals_fn,
                mark_signals_used_in_agenda_fn,
            ) = _import_db_signals()
            supabase_signals = get_curated_signals_fn(limit=30)
        except Exception as e:
            logger.warning(f"[research_engine] Não foi possível carregar sinais do Supabase: {e}")

        if supabase_signals:
            logger.info(f"[research_engine] Usando {len(supabase_signals)} sinais curados do Supabase")
            # Adaptar campos para formato esperado por _intelligence_summary
            for s in supabase_signals:
                s.setdefault("leader_name", s.get("source_name", "?"))
                s.setdefault("platform",    s.get("source_type", "rss"))
                s.setdefault("key_insight", s.get("key_insight") or s.get("title", "")[:100])
            signal_ids_used = [s["id"] for s in supabase_signals if s.get("id")]

            # Usar format_signals_summary do curator para prompt compacto
            try:
                _, _, format_signals_summary = _import_curator()
                intel = format_signals_summary(supabase_signals, max_chars=4000)
            except Exception:
                intel = self._intelligence_summary(supabase_signals)
        else:
            logger.info("[research_engine] Supabase vazio — usando sinais em cache ou quick search")
            signals = self._last_signals or self._quick_search()
            intel   = self._intelligence_summary(signals)

        # Gerar os 15 posts via Claude
        try:
            resp = client.messages.create(
                model      = "claude-sonnet-4-6",
                max_tokens = 8000,
                system     = WEEKLY_AGENDA_SYSTEM,
                messages   = [{"role": "user", "content": (
                    f"Week: {week_ref} (starting {monday.isoformat()})\n\n"
                    f"Current intelligence signals:\n{intel}\n\n"
                    f"Generate 15 posts (5 per platform) for this week."
                )}],
            )
            raw = resp.content[0].text.strip()
            if raw.startswith("```"):
                raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = "\n".join(raw.split("\n")[:-1])
            posts = json.loads(raw)
        except Exception as e:
            logger.error(f"[research_engine] Falha ao gerar agenda: {e}")
            return f"❌ Falha ao gerar agenda semanal: {e}"

        # Salvar cada post no Supabase
        saved_count    = 0
        platform_count = {"x": 0, "linkedin": 0, "instagram": 0}

        for post in posts:
            platform = post.get("platform", "x")
            day_idx  = int(post.get("day_of_week", 0))
            sched    = weekdays.get(day_idx, weekdays[0])

            if supabase_ok and _save_post:
                try:
                    _save_post(
                        platform         = platform,
                        week_reference   = week_ref,
                        scheduled_date   = sched,
                        topic            = post.get("topic", ""),
                        draft_text       = post.get("draft_text", ""),
                        pillar           = post.get("pillar", ""),
                        platform_format  = post.get("platform_format", ""),
                        image_prompt     = post.get("image_prompt", ""),
                        created_by_agent = "research_engine",
                    )
                    saved_count += 1
                    platform_count[platform] = platform_count.get(platform, 0) + 1
                except Exception as e:
                    logger.warning(f"[research_engine] Falha ao salvar post {platform}: {e}")
            else:
                # Supabase indisponível — apenas conta
                saved_count += 1
                platform_count[platform] = platform_count.get(platform, 0) + 1

        # Marcar sinais utilizados na agenda (evita reutilização na próxima semana)
        if signal_ids_used and supabase_ok:
            try:
                (
                    _save_raw2, _get_hashes2,
                    _update_cur2, _get_cur2,
                    mark_used_fn,
                ) = _import_db_signals()
                marked = mark_used_fn(signal_ids_used)
                logger.info(f"[research_engine] {marked} sinais marcados como utilizados na agenda")
            except Exception as e:
                logger.warning(f"[research_engine] Falha ao marcar sinais: {e}")

        summary = (
            f"📅 *Agenda Semanal — {week_ref}*\n\n"
            f"🐦 X: {platform_count.get('x', 0)} posts\n"
            f"💼 LinkedIn: {platform_count.get('linkedin', 0)} posts\n"
            f"📸 Instagram: {platform_count.get('instagram', 0)} posts\n\n"
            f"Total: {saved_count}/15 posts {'salvos no Supabase' if supabase_ok else 'gerados (Supabase indisponível)'}\n"
            f"_Publicação diária às 8h BRT — aprovação via grupos Telegram_"
        )

        try:
            self.notifier.send(summary)
        except Exception:
            pass

        return summary

    # ── Quick search for on-demand content gen when no cache ─────────────────

    def _quick_search(self) -> list:
        """Lightweight search when called on-demand without cached signals."""
        logger.info("[research_engine] Quick search for on-demand content generation")
        queries = [
            "crypto fintech stablecoin infrastructure thought leaders posts 2025",
            "LatAm financial inclusion emerging markets founders insights 2025",
        ]
        raw_results = []
        for q in queries:
            try:
                raw_results.append(self.use_tool("web_search", query=q))
            except Exception as e:
                logger.warning(f"[research_engine] Quick search failed: {e}")

        client = self._get_llm_client()
        return self._extract_signals(
            client,
            "\n\n---\n\n".join(raw_results),
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            self._load_leaders(),
        )

    # ── PDF builder ───────────────────────────────────────────────────────────

    def _build_pdf(
        self,
        signals: list,
        x_post: str,
        linkedin_post: str,
        ig_brief: str,
        comments: list,
        timestamp: str,
    ) -> str:
        sections = []

        # Executive summary
        pillar_counts = {}
        for s in signals:
            p = s.get("pillar", "other")
            pillar_counts[p] = pillar_counts.get(p, 0) + 1

        pillar_summary = " | ".join(
            f"{p.replace('_',' ').title()}: {c}"
            for p, c in sorted(pillar_counts.items(), key=lambda x: -x[1])
        )
        top_voices = ", ".join(
            s.get("leader_name", "?") for s in signals[:8]
        )

        sections.append({
            "heading": "Intelligence Summary",
            "body": (
                f"Cycle: {timestamp}\n"
                f"Total signals: {len(signals)}\n"
                f"Pillar breakdown: {pillar_summary}\n"
                f"Top voices: {top_voices}"
            ),
        })

        # Signals by pillar
        pillar_labels = {
            "infrastructure": "🏗 Infrastructure",
            "inclusion":      "🌍 Inclusion",
            "education":      "📖 Education",
            "future_vision":  "🔮 Future Vision",
        }
        for pillar_key, pillar_label in pillar_labels.items():
            grp = [s for s in signals if s.get("pillar") == pillar_key]
            if not grp:
                continue
            sections.append({
                "heading": pillar_label,
                "items": [
                    f"[{s.get('leader_name','?')} | {s.get('platform','?').upper()} | "
                    f"Score {s.get('relevance_score','?')}/10]  "
                    f"{s.get('key_insight','')}  "
                    f"→ {s.get('post_summary','')[:120]}"
                    for s in grp
                ],
            })

        # Comment suggestions
        if comments:
            sections.append({
                "heading": "💬 Comment Suggestions (Top 5 Posts)",
                "items": [
                    f"[@{c['handle']} on {c['platform'].upper()} | {c['pillar'].replace('_',' ').title()} | "
                    f"Score {c['score']}/10]\n"
                    f"  Insight: {c['insight']}\n"
                    f"  → Comment: {c['comment']}"
                    for c in comments
                ],
            })

        # Ready-to-post content
        sections.append({
            "heading": "🐦 X Post — Ready to Post",
            "body": x_post,
        })
        sections.append({
            "heading": "💼 LinkedIn Post — Ready to Post",
            "body": linkedin_post,
        })
        sections.append({
            "heading": "📸 Instagram Content Brief",
            "body": ig_brief,
        })

        filename = f"intelligence_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}.pdf"
        return self.use_tool(
            "create_pdf",
            title    = "Thought Leadership Intelligence",
            subtitle = f"X • LinkedIn • Instagram  |  {timestamp}",
            sections = sections,
            filename = filename,
        )

    # ── Telegram output ───────────────────────────────────────────────────────

    def _send_telegram_report(
        self,
        signals: list,
        x_post: str,
        linkedin_post: str,
        ig_brief: str,
        timestamp: str,
        pdf_path: str,
    ) -> None:
        # ── 1. PDF with the full report ───────────────────────────────────────
        top_3 = signals[:3]
        top_3_text = "\n".join(
            f"  {i+1}. *{s.get('leader_name','?')}* "
            f"[{s.get('platform','?').upper()} | {s.get('pillar','?').replace('_',' ').title()} | "
            f"Score {s.get('relevance_score','?')}/10]\n"
            f"     _{s.get('key_insight','')}_"
            for i, s in enumerate(top_3)
        )

        pdf_caption = (
            f"🧠 *Thought Leadership Intelligence — {timestamp}*\n"
            f"_{len(signals)} signals across X · LinkedIn · Instagram_\n\n"
            f"*Top 3 signals:*\n{top_3_text}\n\n"
            f"_Full report, comment suggestions and content drafts inside_ 👆"
        )
        self.notifier.send_document(pdf_path, caption=pdf_caption)

        # ── 2. X post ready to copy ───────────────────────────────────────────
        self.notifier.send(
            f"🐦 *X Post — Ready to Post*\n\n{x_post}"
        )

        # ── 3. LinkedIn post ready to copy ────────────────────────────────────
        self.notifier.send(
            f"💼 *LinkedIn Post — Ready to Post*\n\n{linkedin_post[:2000]}"
        )

        # ── 4. Instagram brief ────────────────────────────────────────────────
        self.notifier.send(
            f"📸 *Instagram Brief — Ready to Execute*\n\n{ig_brief[:2000]}"
        )

    # ── LLM client ────────────────────────────────────────────────────────────

    def _get_llm_client(self):
        """Returns Anthropic client. Raises clearly if key is missing."""
        import anthropic
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY not set. Add it to .env and restart."
            )
        return anthropic.Anthropic(api_key=key)

    # ── Status ────────────────────────────────────────────────────────────────

    def _status(self) -> str:
        leaders = self._load_leaders()
        x_count  = sum(1 for l in leaders if l["platform"] == "x")
        li_count = sum(1 for l in leaders if l["platform"] == "linkedin")
        ig_count = sum(1 for l in leaders if l["platform"] == "instagram")

        def _fmt_dt(dt):
            return dt.strftime("%Y-%m-%d %H:%M UTC") if dt else "never"

        return (
            f"🧠 *Research Engine — Status*\n\n"
            f"Running: {'✅ Yes' if self._running else '⏸ No'}\n\n"
            f"*3-Phase Pipeline:*\n"
            f"  📡 Phase 1 (collect every 6h)\n"
            f"     Last: {_fmt_dt(self._last_collection)}\n"
            f"  🔬 Phase 2 (curate daily)\n"
            f"     Last: {_fmt_dt(self._last_curation)}\n"
            f"  📅 Phase 3 (agenda every Monday)\n"
            f"     Last full cycle: {self._last_run or 'never'}\n\n"
            f"Cached signals: {len(self._last_signals)}\n\n"
            f"Thought leaders monitored:\n"
            f"  🐦 X:         {x_count}\n"
            f"  💼 LinkedIn:  {li_count}\n"
            f"  📸 Instagram: {ig_count}\n"
            f"  Total:        {len(leaders)}"
        )

    # ── Scheduler ─────────────────────────────────────────────────────────────

    def start_scheduler(self):
        if self._running:
            return
        self._running = True
        leaders = self._load_leaders()
        self.notifier.send(
            f"🧠 *Research Engine started*\n\n"
            f"*3-Phase Pipeline:*\n"
            f"  📡 Phase 1 — Collect every 6h (RSS free + Haiku)\n"
            f"  🔬 Phase 2 — Curate daily (zero LLM, pure rules)\n"
            f"  📅 Phase 3 — Weekly agenda every Monday (Sonnet only)\n\n"
            f"  Monitoring {len(leaders)} thought leaders "
            f"across X · LinkedIn · Instagram\n"
            f"  Token savings: ~80% vs previous pipeline"
        )
        t = threading.Thread(target=self._scheduler_loop, daemon=True)
        t.start()
        logger.info("[research_engine] Scheduler started")

    def stop_scheduler(self):
        self._running = False
        logger.info("[research_engine] Scheduler stopped")
        return "✅ Research Engine stopped"

    def _scheduler_loop(self):
        """
        3-phase scheduler:
          Phase 1 (collect)  — every 6h via RSS + Haiku, zero Sonnet cost
          Phase 2 (curate)   — daily at ~midnight UTC, pure rules, zero LLM
          Phase 3 (generate) — Monday only, Sonnet generates the weekly agenda

        The legacy _run_cycle() (web_search + Sonnet per cycle) is still
        available via action="research" but is no longer called by the scheduler.
        """
        _CURATE_INTERVAL  = CURATION_INTERVAL_SEC   # 24h
        _COLLECT_INTERVAL = SCAN_INTERVAL_SEC        # 6h
        _SLEEP_TICK       = 60                       # check every 60s

        last_curate_day   = -1    # track by UTC day number
        last_agenda_week  = -1    # track by ISO week number

        while self._running:
            now = datetime.now(timezone.utc)

            # ── Phase 1: Collect — every 6h ───────────────────────────────────
            should_collect = (
                self._last_collection is None
                or (now - self._last_collection).total_seconds() >= _COLLECT_INTERVAL
            )
            if should_collect:
                try:
                    summary = self._phase1_collect()
                    logger.info(f"[research_engine] Scheduler P1: {summary[:80]}")
                except Exception as e:
                    logger.error(f"[research_engine] Phase 1 error: {e}")
                    self.notifier.send(f"⚠️ Research Engine Phase 1 error: {e}")

            # ── Phase 2: Curate — once per day (UTC midnight-ish) ─────────────
            today_num = now.timetuple().tm_yday   # day-of-year
            if today_num != last_curate_day:
                try:
                    summary = self._phase2_curate()
                    logger.info(f"[research_engine] Scheduler P2: {summary[:80]}")
                    last_curate_day = today_num
                except Exception as e:
                    logger.error(f"[research_engine] Phase 2 error: {e}")
                    self.notifier.send(f"⚠️ Research Engine Phase 2 error: {e}")

            # ── Phase 3: Generate agenda — Monday only ────────────────────────
            iso_week = now.isocalendar()[1]
            if now.weekday() == 0 and iso_week != last_agenda_week:
                try:
                    logger.info("[research_engine] Scheduler P3: generating weekly agenda")
                    result = self._create_weekly_agenda()
                    logger.info(f"[research_engine] Scheduler P3: {result[:80]}")
                    last_agenda_week = iso_week
                except Exception as e:
                    logger.error(f"[research_engine] Phase 3 error: {e}")
                    self.notifier.send(f"⚠️ Research Engine Phase 3 error: {e}")

            time.sleep(_SLEEP_TICK)
