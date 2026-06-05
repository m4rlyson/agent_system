"""
collector.py — Fase 1 do pipeline de research: coleta de sinais.

Fontes:
  1. RSS feeds gratuitos (sem LLM) — CoinDesk, The Block, Cointelegraph, etc.
  2. Web search direcionado a thought leaders (Claude Haiku — 10x mais barato)

Cada sinal coletado tem:
  source_type, source_name, title, content, url, published_at, content_hash

O collector NÃO classifica nem gera conteúdo — isso é responsabilidade do curator
e do generator (Fases 2 e 3). Aqui só coletamos dados brutos.
"""

import hashlib
import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Any

import feedparser
import httpx

logger = logging.getLogger(__name__)

# =============================================================================
# RSS feeds por categoria estratégica
# =============================================================================

RSS_FEEDS = {
    # ── Crypto / Fintech ──────────────────────────────────────────────────────
    "coindesk": {
        "url":      "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "pillar":   "infrastructure",
        "weight":   9,
    },
    "theblock": {
        "url":      "https://www.theblock.co/rss.xml",
        "pillar":   "infrastructure",
        "weight":   9,
    },
    "cointelegraph": {
        "url":      "https://cointelegraph.com/rss",
        "pillar":   "infrastructure",
        "weight":   7,
    },
    "decrypt": {
        "url":      "https://decrypt.co/feed",
        "pillar":   "education",
        "weight":   7,
    },
    # finextra removido — bloqueado por Cloudflare (403 mesmo com UA de Safari).
    # Sem solução grátis; precisaria proxy residencial / scraping API.
    # ── LatAm / Emerging Markets ──────────────────────────────────────────────
    "livecoins": {
        "url":      "https://livecoins.com.br/feed/",
        "pillar":   "inclusion",
        "weight":   8,
    },
    # infomoney_cripto removido — categoria retorna 404.
    # O feed `infomoney` geral (abaixo) já cobre as notícias de cripto da casa.
    # ── Future / Tech / Education ─────────────────────────────────────────────
    "mit_tech_review": {
        "url":      "https://www.technologyreview.com/feed/",
        "pillar":   "future_vision",
        "weight":   8,
    },
    # wef_finance removido — bloqueado por Cloudflare (403). Mesmo problema do wef_sustainability.
    # bis_research removido — path RSS retorna 404 (BIS mudou a estrutura).
    # Se reativar, validar antes em https://www.bis.org/rss/
    # ── Liderança, Carreira e Educação ────────────────────────────────────────
    "hbr": {
        # Trocado de feeds.hbr.org/harvardbusiness para hbr.org/feed:
        # o subdomínio antigo dava SSL EOF com LibreSSL 2.8.3 do macOS.
        "url":      "https://hbr.org/feed",
        "pillar":   "leadership",
        "weight":   10,
    },
    "mit_sloan": {
        "url":      "https://sloanreview.mit.edu/feed/",
        "pillar":   "leadership",
        "weight":   9,
    },
    # ── ESG, Diversidade e Filantropia ────────────────────────────────────────
    "greenbiz": {
        # GreenBiz rebrandou pra Trellis em 2024; URL antiga redireciona pra homepage HTML.
        "url":      "https://trellis.net/feed/",
        "pillar":   "esg",
        "weight":   8,
    },
    # wef_sustainability removido — bloqueado por Cloudflare (403).
    # ── Finanças, Investimentos e Mercado ─────────────────────────────────────
    "exame": {
        "url":      "https://exame.com/feed/",
        "pillar":   "finance_markets",
        "weight":   9,
    },
    # reuters_business removido — Reuters descontinuou os RSS públicos
    # (DNS de feeds.reuters.com não resolve mais).
    "infomoney": {
        "url":      "https://www.infomoney.com.br/feed/",
        "pillar":   "finance_markets",
        "weight":   8,
    },
}

# Palavras-chave de alta relevância para pré-filtrar títulos (sem LLM)
HIGH_RELEVANCE_KEYWORDS = {
    # ── Crypto / Fintech ──────────────────────────────────────────────────────
    "infrastructure": [
        "stablecoin", "cbdc", "payment", "settlement", "rails", "swift",
        "interoperability", "tokenization", "defi", "blockchain infrastructure",
        "central bank", "digital currency", "cross-border",
    ],
    "inclusion": [
        "financial inclusion", "unbanked", "remittance", "latam", "brazil",
        "emerging market", "mobile money", "microfinance", "fintech africa",
        "brz", "transfero",
    ],
    "education": [
        "explained", "beginner", "what is", "how does", "education",
        "crypto basics", "blockchain 101", "defi explained",
    ],
    "future_vision": [
        "future of finance", "2030", "macro", "geopolitics", "monetary",
        "systemic", "paradigm", "next decade", "transformation",
    ],
    # ── Coluna Exame: novos pilares ───────────────────────────────────────────
    "leadership": [
        "leadership", "career", "management", "talent", "culture",
        "executive", "productivity", "skill", "mentorship", "coaching",
        "growth mindset", "organizational", "high performance", "team building",
        "liderança", "carreira", "gestão", "talento", "desenvolvimento",
        "aprendizado", "habilidade", "cultura organizacional",
    ],
    "esg": [
        "esg", "sustainability", "sustainable", "diversity", "inclusion",
        "climate", "carbon", "governance", "social impact", "philanthropy",
        "net zero", "gender equality", "dei", "stakeholder", "impact investing",
        "corporate responsibility", "social good", "green", "circular economy",
        "sustentabilidade", "diversidade", "impacto social", "filantropia",
    ],
    "finance_markets": [
        "interest rate", "inflation", "gdp", "recession", "market",
        "investment", "portfolio", "equity", "bond", "fed", "treasury",
        "commodity", "currency", "hedge", "asset allocation", "yield",
        "earnings", "valuation", "venture capital", "private equity",
        "mercado", "investimento", "inflação", "juros", "selic",
        "renda fixa", "renda variável", "bolsa", "ações", "ibovespa",
    ],
}

# Máximo de itens por feed por ciclo
MAX_ITEMS_PER_FEED = 10

# Antiguidade máxima dos artigos (horas)
MAX_AGE_HOURS = 48


def content_hash(text: str) -> str:
    """SHA256 dos primeiros 500 chars — detecta duplicatas exatas."""
    return hashlib.sha256(text[:500].encode("utf-8", errors="replace")).hexdigest()


def _parse_date(entry) -> datetime:
    """Extrai published_at de um item RSS com fallback."""
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        val = getattr(entry, attr, None)
        if val:
            try:
                return datetime(*val[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def _score_title(title: str, summary: str) -> tuple[str, int]:
    """
    Classifica o pillar e dá um score de relevância inicial (sem LLM).
    Retorna (pillar, score 1-10).
    """
    text = (title + " " + summary).lower()

    pillar_scores = {p: 0 for p in HIGH_RELEVANCE_KEYWORDS}
    for pillar, keywords in HIGH_RELEVANCE_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in text:
                pillar_scores[pillar] += 1

    best_pillar = max(pillar_scores, key=pillar_scores.get)
    score_raw   = pillar_scores[best_pillar]

    if score_raw == 0:
        return "infrastructure", 4    # default — artigo de fonte confiável sem keywords específicas
    elif score_raw >= 3:
        return best_pillar, min(9, 5 + score_raw)
    else:
        return best_pillar, 4 + score_raw


# =============================================================================
# Coleta via RSS (sem LLM)
# =============================================================================

def collect_rss(max_age_hours: int = MAX_AGE_HOURS) -> list[dict]:
    """
    Lê todos os RSS feeds configurados.
    Retorna lista de sinais brutos prontos para salvar no Supabase.
    """
    signals     = []
    cutoff      = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    total_feeds = len(RSS_FEEDS)

    logger.info(f"[collector] Iniciando coleta RSS — {total_feeds} feeds, cutoff={max_age_hours}h")

    for feed_name, meta in RSS_FEEDS.items():
        url    = meta["url"]
        pillar = meta.get("pillar", "infrastructure")

        try:
            # Buscar com httpx — segue redirects 301/308 (que feedparser não trata)
            # e usa TLS moderno (resolve EOF de SSL com hosts como hbr.org).
            try:
                resp = httpx.get(
                    url,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
                        "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
                        "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
                    },
                    follow_redirects=True,
                    timeout=15,
                )
                http_status = resp.status_code
                if http_status >= 400:
                    logger.warning(f"[collector] {feed_name}: HTTP {http_status} (after redirects: {resp.url})")
                    feed = feedparser.parse(b"")
                else:
                    feed = feedparser.parse(resp.content)
                bozo     = getattr(feed, "bozo", 0)
                bozo_exc = getattr(feed, "bozo_exception", "")
                if bozo and not feed.entries:
                    logger.warning(
                        f"[collector] {feed_name}: parse fail / bozo={bozo} / err={str(bozo_exc)[:120]}"
                    )
            except httpx.HTTPError as he:
                logger.warning(f"[collector] {feed_name}: httpx error — {str(he)[:140]}")
                feed = feedparser.parse(b"")

            entries = feed.entries[:MAX_ITEMS_PER_FEED]
            count = 0

            for entry in entries:
                pub_date = _parse_date(entry)
                if pub_date < cutoff:
                    continue

                title   = getattr(entry, "title",   "") or ""
                summary = getattr(entry, "summary", "") or ""
                link    = getattr(entry, "link",    "") or ""

                # Conteúdo combinado para hash e score
                full_content = f"{title}\n{summary}"
                if not full_content.strip():
                    continue

                inferred_pillar, score = _score_title(title, summary)
                # Se nenhuma keyword bateu, usa o pillar configurado no feed
                # (ex: artigo do HBR fica "leadership", não "infrastructure")
                final_pillar = inferred_pillar if score > 4 else pillar

                signals.append({
                    "source_type":   "rss",
                    "source_name":   feed_name,
                    "leader_name":   None,
                    "platform":      "web",
                    "title":         title[:500],
                    "content":       full_content[:3000],
                    "url":           link[:1000],
                    "published_at":  pub_date.isoformat(),
                    "content_hash":  content_hash(full_content),
                    "pillar":        final_pillar,
                    "relevance_score": score,
                })
                count += 1

            logger.info(f"[collector] {feed_name}: {count} itens coletados")

        except Exception as e:
            logger.warning(f"[collector] RSS {feed_name} falhou: {e}")

        time.sleep(0.3)   # pausa gentil entre feeds

    logger.info(f"[collector] RSS: {len(signals)} sinais coletados")
    return signals


# =============================================================================
# Coleta direcionada a thought leaders (Claude Haiku — muito mais barato)
# =============================================================================

HAIKU_SYSTEM = """\
You are a signal extraction assistant. Given search results about a specific thought leader,
extract the most relevant recent posts or statements.

For each post found, return a JSON array. Each item:
{
  "title": "short headline or post opening",
  "content": "summary of the post — max 200 words",
  "pillar": "infrastructure|inclusion|education|future_vision|leadership|esg|finance_markets",
  "relevance_score": 1-10,
  "key_insight": "one sentence — the core takeaway"
}

Pillar definitions:
- infrastructure: blockchain, stablecoins, payments, CBDC, DeFi, tokenization
- inclusion: financial inclusion, unbanked, LatAm, emerging markets, mobile money
- education: crypto/fintech education, beginner content, how-to explanations
- future_vision: macro economics, geopolitics, monetary transformation, 2030+ trends
- leadership: leadership, career, management, talent, culture, productivity, mentorship
- esg: ESG, sustainability, diversity, social impact, philanthropy, climate, governance
- finance_markets: markets, investment, inflation, rates, equities, bonds, macro finance

Return ONLY the JSON array. Max 5 items. Focus on original insights, not reposts.
If nothing relevant found, return an empty array: []
"""


def _web_search(query: str, max_results: int = 5) -> str:
    """
    Busca web simples via DuckDuckGo HTML scraping.
    Retorna os snippets como texto plano para passar ao Haiku.
    Não requer API key — usa o endpoint HTML público do DDG.
    """
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        params = {"q": query, "kl": "us-en", "kp": "-1"}
        r = httpx.get(
            "https://html.duckduckgo.com/html/",
            params=params, headers=headers, timeout=10, follow_redirects=True,
        )
        if r.status_code != 200:
            return ""

        # Extração simples de snippets sem BeautifulSoup
        text   = r.text
        results = []
        # DDG wraps results in <a class="result__snippet"> e <a class="result__a">
        import re
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', text, re.DOTALL)
        titles   = re.findall(r'class="result__a"[^>]*>(.*?)</a>',   text, re.DOTALL)

        for i, (title, snippet) in enumerate(zip(titles, snippets)):
            if i >= max_results:
                break
            # Remove tags HTML residuais
            title   = re.sub(r"<[^>]+>", "", title).strip()
            snippet = re.sub(r"<[^>]+>", "", snippet).strip()
            if title or snippet:
                results.append(f"• {title}\n  {snippet}")

        return "\n\n".join(results)

    except Exception as e:
        logger.debug(f"[collector] _web_search falhou: {e}")
        return ""


def _load_leaders_from_supabase(limit: int = 6) -> list[dict]:
    """
    Carrega os `limit` líderes menos recentemente escaneados do Supabase.
    Implementa rotação automática. Fallback silencioso para lista vazia.
    """
    try:
        from db import get_leaders_for_scan
        leaders = get_leaders_for_scan(limit=limit)
        if leaders:
            logger.info(f"[collector] {len(leaders)} líderes carregados do Supabase (rotação por last_scanned_at)")
        return leaders
    except Exception as e:
        logger.warning(f"[collector] Supabase indisponível para líderes: {e}")
        return []


def _mark_leader_scanned(leader_id: str) -> None:
    """Atualiza last_scanned_at e scan_count no Supabase após coleta."""
    if not leader_id:
        return
    try:
        from db import update_leader_scanned
        update_leader_scanned(leader_id)
    except Exception as e:
        logger.debug(f"[collector] Falha ao marcar líder {leader_id} como escaneado: {e}")


def collect_thought_leaders(leaders: list[dict], anthropic_key: str, scan_limit: int = 6) -> list[dict]:
    """
    Faz web searches focados nos thought leaders e usa Claude Haiku para
    extrair sinais estruturados. 10x mais barato que Sonnet para esta tarefa.

    Rotação automática: se `leaders` vier vazio, busca os `scan_limit` líderes
    menos recentes do Supabase. Se Supabase indisponível, usa os primeiros
    `scan_limit` da lista passada.

    leaders: lista de dicts com keys: name, handle, platform, category
             (pode ter também: id — UUID do Supabase para marcar como escaneado)
    """
    import anthropic

    if not anthropic_key:
        logger.warning("[collector] ANTHROPIC_API_KEY não configurado — skip thought leaders")
        return []

    # ── Resolver lista com rotação ────────────────────────────────────────────
    if not leaders:
        # Tentar Supabase primeiro
        sample = _load_leaders_from_supabase(limit=scan_limit)
    else:
        # Tentar Supabase para pegar os menos recentes dessa plataforma/categoria
        supabase_sample = _load_leaders_from_supabase(limit=scan_limit)
        # Se Supabase retornou líderes, usa eles (rotação real)
        # Caso contrário, fatia a lista passada pelo caller
        sample = supabase_sample if supabase_sample else leaders[:scan_limit]

    if not sample:
        logger.warning("[collector] Nenhum líder disponível para scan")
        return []

    logger.info(
        f"[collector] Escaneando {len(sample)} líderes: "
        + ", ".join(l.get("name", "?") for l in sample)
    )

    client  = anthropic.Anthropic(api_key=anthropic_key)
    signals = []

    for leader in sample:
        name     = leader.get("name", "")
        handle   = leader.get("handle", "")
        category = leader.get("category", "infrastructure")

        search_query = (
            f"{name} {handle} crypto fintech stablecoin "
            f"financial infrastructure recent posts 2025"
        )

        # Web search via httpx (DuckDuckGo HTML) + Haiku para extração
        try:
            import json as _json

            # Busca web simples — DuckDuckGo lite (sem API key)
            search_results = _web_search(search_query)

            if not search_results:
                logger.debug(f"[collector] Sem resultados web para {name} — usando síntese Haiku")

            user_prompt = (
                f"Thought leader: {name} ({handle}) — {category}\n\n"
                f"Search results:\n{search_results[:3000] if search_results else 'No results found.'}\n\n"
                f"Based on the above, extract up to 5 high-signal posts or insights from {name}. "
                f"If search results are empty, synthesize based on their known positions on "
                f"crypto, fintech and financial infrastructure."
            )

            resp = client.messages.create(
                model      = "claude-haiku-4-5",
                max_tokens = 1200,
                system     = HAIKU_SYSTEM,
                messages   = [{"role": "user", "content": user_prompt}],
            )

            text = ""
            for block in resp.content:
                if hasattr(block, "text"):
                    text += block.text

            if not text.strip():
                logger.debug(f"[collector] Haiku retornou vazio para {name}")
                continue

            raw = text.strip()
            # Remover markdown code fences (ex: ```json ... ```)
            if "```" in raw:
                parts = raw.split("```")
                for part in parts:
                    part = part.strip()
                    # Remove prefixo de linguagem: "json\n[..." → "[..."
                    if part.startswith("json"):
                        part = part[4:].strip()
                    if part.startswith("[") or part.startswith("{"):
                        raw = part
                        break

            items = _json.loads(raw)
            if not isinstance(items, list):
                items = [items] if isinstance(items, dict) else []

            for item in items:
                full_content = f"{item.get('title','')}\n{item.get('content','')}"
                signals.append({
                    "source_type":    "web_search",
                    "source_name":    handle or name,
                    "leader_name":    name,
                    "platform":       leader.get("platform", "x"),
                    "title":          item.get("title", "")[:500],
                    "content":        full_content[:3000],
                    "url":            "",
                    "published_at":   datetime.now(timezone.utc).isoformat(),
                    "content_hash":   content_hash(full_content),
                    "pillar":         item.get("pillar", category),
                    "relevance_score": item.get("relevance_score", 5),
                    "key_insight":    item.get("key_insight", "")[:500],
                })

            # Marcar líder como escaneado (atualiza last_scanned_at para rotação)
            _mark_leader_scanned(leader.get("id", ""))
            logger.info(f"[collector] {name}: {len(items)} sinais via Haiku")

        except Exception as e:
            logger.warning(f"[collector] Haiku search falhou para {name}: {e}")

        time.sleep(2)   # pausa entre líderes

    logger.info(f"[collector] Thought leaders: {len(signals)} sinais coletados")
    return signals


# =============================================================================
# Ponto de entrada
# =============================================================================

def run_collection(leaders: list[dict], anthropic_key: str) -> list[dict]:
    """
    Executa a coleta completa (RSS + thought leaders).
    Retorna lista unificada de sinais brutos.
    """
    rss_signals    = collect_rss()
    leader_signals = collect_thought_leaders(leaders, anthropic_key)
    all_signals    = rss_signals + leader_signals

    logger.info(
        f"[collector] Coleta concluída — "
        f"RSS: {len(rss_signals)} | Leaders: {len(leader_signals)} | "
        f"Total: {len(all_signals)}"
    )
    return all_signals
