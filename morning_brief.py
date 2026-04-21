#!/usr/bin/env python3
"""
morning_brief.py — Daily intelligence brief with ZERO Anthropic credits.

Pipeline:
  Phase 1 — Collection (FREE):
    • RSS feeds via feedparser (19 sources)
    • DuckDuckGo web search for thought leaders (no API key needed)

  Phase 2 — Curation (FREE):
    • Rule-based scoring by curator.py (no LLM)
    • Deduplication via content_hash vs Supabase

  Phase 3 — Generation (OpenAI gpt-4o-mini — much cheaper than Claude):
    • Today's X post (EN + PT-BR)
    • LinkedIn hook
    • Instagram brief
    • Weekly agenda post suggestions

  Phase 4 — Persistence & Notification (FREE):
    • Save signals to Supabase agents.signals_raw
    • Save posts to Supabase agenda.posts
    • Send brief to Telegram

Usage:
  python morning_brief.py                 # Full run
  python morning_brief.py --collect-only  # Collect + curate, skip generation
  python morning_brief.py --generate-only # Load from Supabase, skip collection
  python morning_brief.py --dry-run       # No Supabase/Telegram writes
  python morning_brief.py --no-telegram   # Skip Telegram notification
  python morning_brief.py --no-agenda     # Skip saving posts to agenda
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone, date
from pathlib import Path

# ── Setup: must be called before any local imports ───────────────────────────
BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))
os.chdir(BASE_DIR)

from dotenv import load_dotenv
load_dotenv(BASE_DIR / ".env", override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("morning_brief")

# ── Weekly calendar (mirrors x_agent's fixed calendar) ───────────────────────
WEEKLY_THEMES = {
    0: {"theme": "Próximo Nível",              "pillar": "future_vision",   "tone": "visionary & provocative"},
    1: {"theme": "Inovação e Transformação",   "pillar": "infrastructure",  "tone": "analytical & strategic"},
    2: {"theme": "Regulatório",                "pillar": "infrastructure",  "tone": "direct & educational"},
    3: {"theme": "Execução Prática",           "pillar": "education",       "tone": "operational & authentic"},
    4: {"theme": "IA — Aplicações",            "pillar": "future_vision",   "tone": "curious & strategic"},
    5: {"theme": "Motivacional Técnico",       "pillar": "inclusion",       "tone": "inspiring but concrete"},
    6: {"theme": "Reflexão Profunda",          "pillar": "inclusion",       "tone": "reflective & human"},
}

MARLYSON_CONTEXT = """\
Márlyson Silva — Chairman and Co-Founder of Transfero (BRZ stablecoin, LatAm \
crypto/fintech, Crypto Valley Switzerland, $5–10M/day volume). Grew up in Nova \
Iguaçu, Baixada Fluminense, Rio. His conviction: the next generation of financial \
infrastructure will be built by people who were never supposed to build it.\
"""


# =============================================================================
# LLM: OpenAI gpt-4o-mini (replaces all Anthropic/Claude calls)
# =============================================================================

def _openai_client():
    from openai import OpenAI
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise EnvironmentError("OPENAI_API_KEY not set — cannot run generation phase")
    return OpenAI(api_key=key)


def llm(system: str, user: str, model: str = "gpt-4o-mini", max_tokens: int = 2000) -> str:
    """
    Unified LLM call using OpenAI — NO Anthropic credits consumed.
    Model: gpt-4o-mini (default) for cheap extraction/generation tasks.
    """
    client = _openai_client()
    resp = client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
    )
    return resp.choices[0].message.content or ""


def _parse_json_from_llm(text: str):
    """Strip markdown fences and parse JSON from LLM output."""
    raw = text.strip()
    if "```" in raw:
        for part in raw.split("```"):
            part = part.strip()
            if part.startswith("json"):
                part = part[4:].strip()
            if part.startswith(("[", "{")):
                raw = part
                break
    return json.loads(raw)


# =============================================================================
# Phase 1: Collection — RSS + DuckDuckGo thought leaders
# =============================================================================

def phase1_collect(openai_key_available: bool = True) -> list[dict]:
    """
    Collect raw signals from:
      1. RSS feeds (feedparser) — FREE
      2. DuckDuckGo search + OpenAI extraction for thought leaders — NO Anthropic
    """
    from agents.research_engine.collector import (
        collect_rss,
        _web_search,
        content_hash,
        HAIKU_SYSTEM,
    )

    logger.info("▶ Phase 1: Collection")

    # ── RSS (free) ────────────────────────────────────────────────────────────
    rss_signals = collect_rss()
    logger.info(f"  RSS: {len(rss_signals)} signals")

    # ── Thought leaders via DuckDuckGo + OpenAI ───────────────────────────────
    leader_signals = []
    if openai_key_available and os.environ.get("OPENAI_API_KEY"):
        leaders = _load_leaders(limit=6)
        if leaders:
            leader_signals = _collect_leaders_openai(leaders, _web_search, content_hash, HAIKU_SYSTEM)
    else:
        logger.info("  Thought leaders: skipped (no OpenAI key or disabled)")

    all_signals = rss_signals + leader_signals
    logger.info(f"  Total collected: {len(all_signals)} (RSS: {len(rss_signals)}, Leaders: {len(leader_signals)})")
    return all_signals


def _load_leaders(limit: int = 6) -> list[dict]:
    """Load thought leaders — Supabase first, CSV fallback."""
    try:
        from db import get_leaders_for_scan
        leaders = get_leaders_for_scan(limit=limit)
        if leaders:
            logger.info(f"  Leaders: {len(leaders)} loaded from Supabase")
            return leaders
    except Exception as e:
        logger.warning(f"  Supabase leaders unavailable: {e}")

    csv_path = BASE_DIR / "agents/research_engine/thought_leaders.csv"
    if csv_path.exists():
        import csv
        with open(csv_path) as f:
            leaders = list(csv.DictReader(f))
        logger.info(f"  Leaders: {len(leaders)} loaded from CSV (fallback)")
        return leaders[:limit]
    return []


def _collect_leaders_openai(leaders, _web_search, content_hash, HAIKU_SYSTEM) -> list[dict]:
    """
    Collect thought leader signals using DuckDuckGo + gpt-4o-mini extraction.
    Same logic as collector.py's collect_thought_leaders() but using OpenAI.
    """
    signals = []
    for leader in leaders:
        name     = leader.get("name", "")
        handle   = leader.get("handle", "")
        category = leader.get("category", "infrastructure")

        query = f"{name} {handle} crypto fintech stablecoin financial infrastructure recent 2025 2026"
        search_text = _web_search(query)

        user_prompt = (
            f"Thought leader: {name} ({handle}) — {category}\n\n"
            f"Search results:\n{search_text[:3000] if search_text else 'No results.'}\n\n"
            f"Extract up to 5 high-signal posts/insights from {name}. "
            f"If no results, synthesize from their known positions on crypto/fintech/financial infrastructure."
        )

        try:
            text  = llm(HAIKU_SYSTEM, user_prompt, model="gpt-4o-mini", max_tokens=1200)
            items = _parse_json_from_llm(text)
            if isinstance(items, dict):
                items = [items]
            if not isinstance(items, list):
                items = []

            for item in items:
                full = f"{item.get('title','')}\n{item.get('content','')}"
                signals.append({
                    "source_type":    "web_search",
                    "source_name":    handle or name,
                    "leader_name":    name,
                    "platform":       leader.get("platform", "x"),
                    "title":          item.get("title", "")[:500],
                    "content":        full[:3000],
                    "url":            "",
                    "published_at":   datetime.now(timezone.utc).isoformat(),
                    "content_hash":   content_hash(full),
                    "pillar":         item.get("pillar", category),
                    "relevance_score": item.get("relevance_score", 5),
                    "key_insight":    item.get("key_insight", "")[:500],
                })

            logger.info(f"  {name}: {len(items)} signals")
            # Mark leader scanned in Supabase (for rotation)
            if leader.get("id"):
                try:
                    from db import update_leader_scanned
                    update_leader_scanned(leader["id"])
                except Exception:
                    pass

        except Exception as e:
            logger.warning(f"  {name}: extraction failed — {e}")

        time.sleep(1)

    return signals


# =============================================================================
# Phase 2: Curation — pure Python rules, zero LLM cost
# =============================================================================

def phase2_curate(signals: list[dict]) -> list[dict]:
    """
    Deduplicate + score signals using curator.py rules — NO LLM, FREE.
    """
    from agents.research_engine.curator import curate

    logger.info("▶ Phase 2: Curation")

    existing_hashes = _get_existing_hashes()
    curated = curate(signals, existing_hashes)

    top = [s for s in curated if s.get("is_curated") and s.get("relevance_score", 0) >= 7]
    logger.info(f"  Curated: {len([s for s in curated if s.get('is_curated')])} | "
                f"Top signals (≥7): {len(top)}")
    return curated


def _get_existing_hashes() -> set:
    try:
        from db import get_existing_hashes
        hashes = get_existing_hashes()
        logger.info(f"  Existing hashes from Supabase: {len(hashes)}")
        return hashes
    except Exception as e:
        logger.warning(f"  Could not load existing hashes: {e}")
        return set()


# =============================================================================
# Phase 3: Generation — OpenAI gpt-4o-mini, NO Anthropic credits
# =============================================================================

X_POST_SYSTEM = f"""\
You are the official X (Twitter) ghostwriter for {MARLYSON_CONTEXT}

POSITIONING:
  Márlyson IS: infrastructure builder, global strategist, financial inclusion defender
  Márlyson is NOT: trader, crypto influencer, market price commentator

TONE:
  • Clear and direct — no jargon, no complex language
  • Strategic and visionary — speaks to trends, not daily price action
  • Confident, never aggressive
  • Educational — explains complex topics simply
  • Grounded in operator experience (BRZ, LatAm, Transfero)

POST STRUCTURE:
  Line 1: Strong insight or counterintuitive data point (NEVER a question)
  Line 2: Explanation or context
  Line 3: Strategic conclusion or conviction close

RULES:
  • English post — professional, not informal
  • PT-BR version: translate + adapt tone for Brazilian audience
  • No emojis (max 1 if truly necessary)
  • No hashtags or max 2 (#BRZ #Stablecoins)
  • One idea per post — no multi-topic sprawl
  • 3–5 lines max

Return EXACTLY this format (no extra text):
EN:
[English post text]

PT-BR:
[Portuguese post text]
"""

LINKEDIN_SYSTEM = f"""\
You are the LinkedIn ghostwriter for {MARLYSON_CONTEXT}

Style:
  • Opens with personal story or counterintuitive data point (NEVER a question)
  • 150–250 words — enough depth, short enough to read fully
  • Structure: hook → context → insight → conviction close
  • No bullet-point overload — paragraphs feel more authentic
  • One clear takeaway per post
  • Closes with strong POV, not a question
  • Max 3 hashtags (#BRZ #LatAmFintech #Stablecoins)

Return only the post text, starting with ✅
"""

INSTAGRAM_SYSTEM = f"""\
You are the Instagram content strategist for {MARLYSON_CONTEXT}

Output a FULL CONTENT BRIEF with exactly these sections:

📸 VISUAL CONCEPT
Describe the image in detail — composition, colors, mood, any text overlays.
Enough for a designer or AI image generator to recreate it.

✍️ CAPTION
- Hook in the first line (stops the scroll)
- 3–5 short paragraphs, conversational and punchy
- No corporate language
- Max 150 words

#️⃣ HASHTAGS
10–15 hashtags: mix of broad (#crypto #fintech) and LatAm niche (#BRZ #FintechBrasil)

💡 POSTING TIP
Best format (Reel/Carousel/Single), posting time, engagement tactic.
"""

BRIEF_SUMMARY_SYSTEM = f"""\
You are a content intelligence analyst for {MARLYSON_CONTEXT}

Analyze today's intelligence signals and return a JSON object with:
{{
  "top_signals": [
    {{"title": "...", "pillar": "...", "key_insight": "...", "score": 8, "source": "..."}}
  ],
  "pillar_focus": "infrastructure|inclusion|education|future_vision",
  "dominant_narrative": "one sentence describing today's main theme",
  "content_angle": "the best angle for content today based on signals"
}}

top_signals: top 3 signals only. pillar_focus: most dominant pillar in today's signals.
Return ONLY the JSON object.
"""


def phase3_generate(curated: list[dict], today_theme: dict) -> dict:
    """
    Generate morning content using OpenAI gpt-4o-mini — NO Anthropic credits.
    Returns a structured brief dict.
    """
    logger.info("▶ Phase 3: Generation (OpenAI gpt-4o-mini)")

    from agents.research_engine.curator import format_signals_summary

    top_signals = sorted(
        [s for s in curated if s.get("relevance_score", 0) >= 6],
        key=lambda s: s.get("relevance_score", 0),
        reverse=True,
    )[:15]

    if not top_signals:
        logger.warning("  No top signals — brief will be minimal")

    signals_text = format_signals_summary(top_signals)
    theme        = today_theme["theme"]
    pillar       = today_theme["pillar"]
    tone         = today_theme["tone"]
    today_str    = date.today().isoformat()

    context_prompt = (
        f"Today's theme: '{theme}' | Pillar: {pillar.upper()} | Tone: {tone}\n"
        f"Date: {today_str}\n\n"
        f"Intelligence signals:\n{signals_text}"
    )

    brief = {
        "date":           today_str,
        "week_day":       date.today().weekday(),
        "theme":          theme,
        "pillar":         pillar,
        "generated_at":   datetime.now(timezone.utc).isoformat(),
        "signals_count":  len(top_signals),
        "model_used":     "gpt-4o-mini",
    }

    # ── 1. Summary analysis ───────────────────────────────────────────────────
    logger.info("  Generating summary analysis...")
    try:
        text = llm(BRIEF_SUMMARY_SYSTEM, context_prompt, max_tokens=800)
        analysis = _parse_json_from_llm(text)
        brief["top_signals"]         = analysis.get("top_signals", [])
        brief["pillar_focus"]        = analysis.get("pillar_focus", pillar)
        brief["dominant_narrative"]  = analysis.get("dominant_narrative", "")
        brief["content_angle"]       = analysis.get("content_angle", "")
    except Exception as e:
        logger.warning(f"  Summary analysis failed: {e}")
        brief["top_signals"] = [
            {"title": s.get("title",""), "pillar": s.get("pillar",""),
             "key_insight": s.get("key_insight", s.get("content","")[:100]),
             "score": s.get("relevance_score", 5), "source": s.get("source_name","")}
            for s in top_signals[:3]
        ]
        brief["pillar_focus"] = pillar

    # ── 2. X Post ─────────────────────────────────────────────────────────────
    logger.info("  Generating X post...")
    try:
        x_prompt = (
            f"Today's theme: '{theme}' (tone: {tone})\n\n"
            f"Signals:\n{signals_text[:3000]}\n\n"
            f"Write one X post for Márlyson based on the strongest signal above."
        )
        x_text = llm(X_POST_SYSTEM, x_prompt, max_tokens=600)
        x_en, x_ptbr = _parse_bilingual_post(x_text)
        brief["x_post"] = {"en": x_en, "ptbr": x_ptbr}
    except Exception as e:
        logger.warning(f"  X post failed: {e}")
        brief["x_post"] = {"en": "", "ptbr": ""}

    # ── 3. LinkedIn ───────────────────────────────────────────────────────────
    logger.info("  Generating LinkedIn post...")
    try:
        li_prompt = (
            f"Today's theme: '{theme}' | Pillar: {pillar.upper()}\n\n"
            f"Signals:\n{signals_text[:3000]}\n\n"
            f"Write one LinkedIn post for Márlyson."
        )
        brief["linkedin_post"] = llm(LINKEDIN_SYSTEM, li_prompt, max_tokens=800)
    except Exception as e:
        logger.warning(f"  LinkedIn post failed: {e}")
        brief["linkedin_post"] = ""

    # ── 4. Instagram ──────────────────────────────────────────────────────────
    logger.info("  Generating Instagram brief...")
    try:
        ig_prompt = (
            f"Today's theme: '{theme}' | Pillar: {pillar.upper()}\n\n"
            f"Signals:\n{signals_text[:2000]}\n\n"
            f"Create a full Instagram content brief for Márlyson."
        )
        brief["instagram_brief"] = llm(INSTAGRAM_SYSTEM, ig_prompt, max_tokens=1000)
    except Exception as e:
        logger.warning(f"  Instagram brief failed: {e}")
        brief["instagram_brief"] = ""

    logger.info("  Generation complete")
    return brief


def _parse_bilingual_post(text: str) -> tuple[str, str]:
    """Parse EN:/PT-BR: formatted post into two strings."""
    en, ptbr = "", ""
    lines = text.strip().split("\n")
    mode = None
    en_lines, ptbr_lines = [], []
    for line in lines:
        if line.strip().startswith("EN:"):
            mode = "en"
            rest = line.strip()[3:].strip()
            if rest:
                en_lines.append(rest)
        elif line.strip().startswith("PT-BR:"):
            mode = "ptbr"
            rest = line.strip()[6:].strip()
            if rest:
                ptbr_lines.append(rest)
        elif mode == "en":
            en_lines.append(line)
        elif mode == "ptbr":
            ptbr_lines.append(line)
    en   = "\n".join(en_lines).strip()
    ptbr = "\n".join(ptbr_lines).strip()
    return en, ptbr


# =============================================================================
# Phase 4: Persistence — Supabase + Telegram
# =============================================================================

def phase4_save(curated: list[dict], brief: dict, dry_run: bool = False) -> dict:
    """Save signals + agenda posts to Supabase. Returns save stats."""
    logger.info("▶ Phase 4: Persistence")
    stats = {"signals_saved": 0, "agenda_posts_saved": 0}

    if dry_run:
        logger.info("  [DRY-RUN] Skipping Supabase writes")
        return stats

    # ── Save signals ──────────────────────────────────────────────────────────
    curated_only = [s for s in curated if s.get("is_curated")]
    try:
        from db import save_raw_signals, update_signals_curation
        saved = save_raw_signals(curated_only)
        update_signals_curation(curated_only)
        stats["signals_saved"] = saved
        logger.info(f"  Signals saved: {saved}")
    except Exception as e:
        logger.warning(f"  Signal save failed: {e}")

    # ── Save agenda posts ─────────────────────────────────────────────────────
    try:
        from db import save_agenda_post
        today    = date.today()
        week_ref = today.strftime("%Y-W%W")

        posts_to_save = []
        if brief.get("x_post", {}).get("en"):
            posts_to_save.append({
                "platform":        "x",
                "topic":           brief.get("theme", ""),
                "draft_text":      f"EN:\n{brief['x_post']['en']}\n\nPT-BR:\n{brief['x_post'].get('ptbr','')}",
                "pillar":          brief.get("pillar_focus", brief.get("pillar", "")),
                "platform_format": "tweet",
            })
        if brief.get("linkedin_post"):
            posts_to_save.append({
                "platform":        "linkedin",
                "topic":           brief.get("theme", ""),
                "draft_text":      brief["linkedin_post"],
                "pillar":          brief.get("pillar_focus", brief.get("pillar", "")),
                "platform_format": "artigo",
            })
        if brief.get("instagram_brief"):
            posts_to_save.append({
                "platform":        "instagram",
                "topic":           brief.get("theme", ""),
                "draft_text":      brief["instagram_brief"],
                "pillar":          brief.get("pillar_focus", brief.get("pillar", "")),
                "platform_format": "carrossel",
            })

        for p in posts_to_save:
            try:
                save_agenda_post(
                    platform         = p["platform"],
                    week_reference   = week_ref,
                    scheduled_date   = today.isoformat(),
                    topic            = p["topic"],
                    draft_text       = p["draft_text"],
                    pillar           = p.get("pillar", ""),
                    platform_format  = p.get("platform_format", ""),
                    created_by_agent = "morning_brief",
                )
                stats["agenda_posts_saved"] += 1
            except Exception as e:
                logger.warning(f"  Agenda post save failed ({p['platform']}): {e}")

        logger.info(f"  Agenda posts saved: {stats['agenda_posts_saved']}")
    except Exception as e:
        logger.warning(f"  Agenda save failed: {e}")

    return stats


def send_telegram(brief: dict, stats: dict, dry_run: bool = False) -> bool:
    """Send morning brief to Telegram group."""
    if dry_run:
        logger.info("  [DRY-RUN] Skipping Telegram")
        return True

    token   = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_X_GROUP_ID", "")
    if not token or not chat_id:
        logger.warning("  Telegram not configured — skipping")
        return False

    now   = datetime.now().strftime("%d/%m %H:%M")
    day   = brief.get("week_day", 0)
    theme = brief.get("theme", "")
    pfocus = brief.get("pillar_focus", brief.get("pillar", "")).upper()

    lines = [
        f"🌅 *MORNING BRIEF — {now}*",
        f"📅 *{WEEKLY_THEMES.get(day, {}).get('theme', theme)}*",
        f"🎯 Pillar: `{pfocus}`",
        f"📊 {stats.get('signals_saved', '?')} signals collected",
        "",
    ]

    # Top signals
    top = brief.get("top_signals", [])
    if top:
        lines.append("📌 *TOP SIGNALS:*")
        for i, sig in enumerate(top[:3], 1):
            lines.append(
                f"{i}\\. `[{sig.get('pillar','').upper()} | {sig.get('score','?')}/10]`"
            )
            lines.append(f"   {sig.get('title','')[:80]}")
            if sig.get("key_insight"):
                lines.append(f"   💡 _{sig['key_insight'][:90]}_")
        lines.append("")

    # Dominant narrative
    if brief.get("dominant_narrative"):
        lines.append(f"🔍 *Today's angle:* {brief['dominant_narrative'][:150]}")
        lines.append("")

    # X post
    x_en = brief.get("x_post", {}).get("en", "")
    if x_en:
        lines += ["🐦 *X POST (EN):*", x_en[:500], ""]

    x_ptbr = brief.get("x_post", {}).get("ptbr", "")
    if x_ptbr:
        lines += ["🇧🇷 *X POST (PT-BR):*", x_ptbr[:500], ""]

    # LinkedIn hook (first 200 chars)
    li = brief.get("linkedin_post", "")
    if li:
        hook = li[:200].replace("\n", " ")
        lines += [f"💼 *LinkedIn hook:* {hook}...", ""]

    lines.append(f"✅ Agenda: {stats.get('agenda_posts_saved', 0)} posts saved")

    text = "\n".join(lines)

    import httpx
    try:
        r = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=15,
        )
        r.raise_for_status()
        logger.info("  Telegram sent ✓")
        return True
    except Exception as e:
        logger.error(f"  Telegram failed: {e}")
        # Try without Markdown
        try:
            plain = text.replace("*", "").replace("`", "").replace("_", "")
            r = httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": plain},
                timeout=15,
            )
            r.raise_for_status()
            logger.info("  Telegram sent (plain text) ✓")
            return True
        except Exception as e2:
            logger.error(f"  Telegram plain send also failed: {e2}")
            return False


# =============================================================================
# Output: print + save JSON
# =============================================================================

def print_brief(brief: dict, stats: dict):
    sep = "=" * 65
    print(f"\n{sep}")
    print("  MORNING BRIEF")
    print(sep)
    print(f"  Date       : {brief.get('date')}")
    print(f"  Theme      : {brief.get('theme')}")
    print(f"  Pillar     : {brief.get('pillar_focus', brief.get('pillar','')).upper()}")
    print(f"  Signals    : {brief.get('signals_count')} used | {stats.get('signals_saved')} saved")
    print(f"  Agenda     : {stats.get('agenda_posts_saved')} posts saved to Supabase")
    print(f"  Model      : {brief.get('model_used','gpt-4o-mini')} (no Anthropic credits)")
    print()

    if brief.get("dominant_narrative"):
        print(f"  Narrative  : {brief['dominant_narrative']}")
        print()

    top = brief.get("top_signals", [])
    if top:
        print("  TOP SIGNALS:")
        for i, s in enumerate(top[:3], 1):
            print(f"  {i}. [{s.get('pillar','').upper()} | {s.get('score','?')}/10] {s.get('title','')[:70]}")
            if s.get("key_insight"):
                print(f"     → {s['key_insight'][:90]}")
        print()

    if brief.get("x_post", {}).get("en"):
        print("  X POST (EN):")
        for line in brief["x_post"]["en"].split("\n"):
            print(f"  {line}")
        print()

    if brief.get("x_post", {}).get("ptbr"):
        print("  X POST (PT-BR):")
        for line in brief["x_post"]["ptbr"].split("\n"):
            print(f"  {line}")
        print()

    if brief.get("linkedin_post"):
        print("  LINKEDIN (first 300 chars):")
        print(f"  {brief['linkedin_post'][:300]}...")
        print()

    print(sep)


def save_brief_json(brief: dict, output_path: str = "") -> str:
    Path("outputs").mkdir(exist_ok=True)
    if not output_path:
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        output_path = f"outputs/morning_brief_{ts}.json"
    Path(output_path).write_text(
        json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return output_path


# =============================================================================
# Main
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="Morning Brief — Zero Anthropic credits")
    parser.add_argument("--collect-only",  action="store_true", help="Phase 1+2 only (no generation)")
    parser.add_argument("--generate-only", action="store_true", help="Phase 3 only (load signals from Supabase)")
    parser.add_argument("--dry-run",       action="store_true", help="No Supabase/Telegram writes")
    parser.add_argument("--no-telegram",   action="store_true", help="Skip Telegram notification")
    parser.add_argument("--no-agenda",     action="store_true", help="Skip saving posts to agenda")
    parser.add_argument("--no-leaders",    action="store_true", help="Skip thought leader scanning")
    parser.add_argument("--output",        type=str, default="", help="Output JSON file path")
    args = parser.parse_args()

    logger.info("=" * 65)
    logger.info("  MORNING BRIEF — Zero Anthropic Credits")
    logger.info("=" * 65)

    # Today's theme
    today_theme = WEEKLY_THEMES[date.today().weekday()]
    logger.info(f"  Today: {date.today().isoformat()} | Theme: {today_theme['theme']}")

    curated = []

    # ── Phases 1 + 2 ─────────────────────────────────────────────────────────
    if not args.generate_only:
        raw     = phase1_collect(openai_key_available=not args.no_leaders)
        curated = phase2_curate(raw)
    else:
        logger.info("▶ Phase 1+2: Skipped (--generate-only)")
        try:
            from db import get_curated_signals
            curated = get_curated_signals(limit=30)
            logger.info(f"  Loaded {len(curated)} signals from Supabase")
        except Exception as e:
            logger.error(f"  Could not load signals from Supabase: {e}")
            sys.exit(1)

    if args.collect_only:
        # Just print summary and exit
        top = sorted(
            [s for s in curated if s.get("relevance_score", 0) >= 7],
            key=lambda s: s.get("relevance_score", 0), reverse=True,
        )[:10]
        logger.info("=" * 65)
        logger.info("  TOP SIGNALS (score ≥ 7):")
        for s in top:
            logger.info(f"  [{s.get('pillar','?').upper()} | {s.get('relevance_score','?')}/10] {s.get('title','')[:70]}")
        logger.info("=" * 65)
        logger.info("Done (collect-only mode)")
        return

    # ── Phase 3: Generate ─────────────────────────────────────────────────────
    try:
        brief = phase3_generate(curated, today_theme)
    except EnvironmentError as e:
        logger.error(f"Generation phase failed: {e}")
        logger.info("Falling back to no-generation mode (signals only)")
        brief = {
            "date":          date.today().isoformat(),
            "week_day":      date.today().weekday(),
            "theme":         today_theme["theme"],
            "pillar":        today_theme["pillar"],
            "generated_at":  datetime.now(timezone.utc).isoformat(),
            "signals_count": len([s for s in curated if s.get("relevance_score",0) >= 6]),
            "model_used":    "none",
            "top_signals": [
                {"title": s.get("title",""), "pillar": s.get("pillar",""),
                 "key_insight": s.get("key_insight",""), "score": s.get("relevance_score",0)}
                for s in sorted(curated, key=lambda x: x.get("relevance_score",0), reverse=True)[:3]
            ],
            "x_post": {"en": "", "ptbr": ""},
            "linkedin_post": "",
            "instagram_brief": "",
        }

    # ── Phase 4: Save ─────────────────────────────────────────────────────────
    save_dry = args.dry_run or args.no_agenda
    stats = phase4_save(curated, brief, dry_run=save_dry)

    # Override signals_saved even if no-agenda
    if args.dry_run is False and args.no_agenda is False:
        pass  # already saved
    elif args.dry_run is False:
        # Save signals but not agenda
        try:
            from db import save_raw_signals, update_signals_curation
            curated_only = [s for s in curated if s.get("is_curated")]
            stats["signals_saved"] = save_raw_signals(curated_only)
            update_signals_curation(curated_only)
        except Exception:
            pass

    # ── Output ────────────────────────────────────────────────────────────────
    brief["save_stats"] = stats
    out_path = save_brief_json(brief, args.output)
    logger.info(f"  Brief JSON: {out_path}")

    print_brief(brief, stats)

    # ── Telegram ──────────────────────────────────────────────────────────────
    if not args.no_telegram:
        send_telegram(brief, stats, dry_run=args.dry_run)

    logger.info("✅ Morning Brief complete")
    return brief


if __name__ == "__main__":
    main()
