"""
curator.py — Fase 2 do pipeline: curadoria de sinais sem LLM.

Responsabilidades:
  1. Deduplicação por content_hash (sem LLM)
  2. Scoring por regras (recência + relevância + fonte)
  3. Filtragem de baixa qualidade
  4. Marcação de sinais prontos para geração de conteúdo

Sem nenhuma chamada LLM — custo zero desta fase.
"""

import hashlib
import logging
from datetime import datetime, timezone, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# =============================================================================
# Pesos de fontes (para boost no score final)
# =============================================================================

SOURCE_WEIGHTS = {
    # Alta autoridade — Crypto / Fintech
    "bis_research":       1.5,
    "wef_finance":        1.4,
    "coindesk":           1.3,
    "theblock":           1.3,
    "finextra":           1.2,
    "mit_tech_review":    1.2,

    # Média autoridade — Crypto / Fintech
    "cointelegraph":      1.1,
    "decrypt":            1.0,
    "livecoins":          1.0,
    "infomoney_cripto":   1.0,

    # Liderança, Carreira e Educação
    "hbr":                1.5,   # Harvard Business Review — autoridade máxima
    "mit_sloan":          1.4,   # MIT Sloan Management Review

    # ESG, Diversidade e Filantropia
    "greenbiz":           1.3,
    "wef_sustainability": 1.4,

    # Finanças, Investimentos e Mercado
    "exame":              1.3,   # Exame — relevância direta para a coluna
    "reuters_business":   1.3,
    "infomoney":          1.1,

    # Thought leaders (web_search) — boost adicional
    "web_search":         1.3,
}

# Score mínimo para o sinal ser considerado "curated"
MIN_SCORE_TO_CURATE = 4

# Score mínimo para entrar na agenda semanal
MIN_SCORE_FOR_AGENDA = 7

# Máximo de sinais curados por ciclo (evita spam na agenda)
MAX_CURATED_PER_CYCLE = 30

# Penalidade por antiguidade (horas)
AGE_PENALTY = {
    0:  0.0,    # menos de 6h: sem penalidade
    6:  0.1,    # 6-12h: -10%
    12: 0.2,    # 12-24h: -20%
    24: 0.4,    # 24-48h: -40%
}


def _age_penalty(published_at_iso: str) -> float:
    """Retorna penalidade (0.0 a 0.5) baseada na antiguidade do sinal."""
    try:
        pub = datetime.fromisoformat(published_at_iso.replace("Z", "+00:00"))
        age_hours = (datetime.now(timezone.utc) - pub).total_seconds() / 3600
    except Exception:
        return 0.2  # fallback conservador

    if age_hours < 6:
        return AGE_PENALTY[0]
    elif age_hours < 12:
        return AGE_PENALTY[6]
    elif age_hours < 24:
        return AGE_PENALTY[12]
    else:
        return AGE_PENALTY[24]


def _compute_final_score(signal: dict) -> float:
    """
    Score final sem LLM:
      base = relevance_score (1-10)
      × source_weight
      - age_penalty × base
    """
    base_score  = float(signal.get("relevance_score") or 5)
    source      = signal.get("source_name", "")
    source_type = signal.get("source_type", "")

    # Peso da fonte
    weight = SOURCE_WEIGHTS.get(source, 1.0)
    if source_type == "web_search":
        weight = max(weight, SOURCE_WEIGHTS["web_search"])

    # Penalidade por antiguidade
    pub_at  = signal.get("published_at", "")
    penalty = _age_penalty(pub_at)

    # Score final (arredondado para inteiro, máximo 10)
    score = base_score * weight * (1 - penalty)
    return round(min(score, 10.0), 1)


def _is_low_quality(signal: dict) -> bool:
    """
    Filtros rápidos de baixa qualidade sem LLM.
    Retorna True se o sinal deve ser descartado.
    """
    content = (signal.get("content") or "").lower()
    title   = (signal.get("title")   or "").lower()
    text    = title + " " + content

    # Muito curto
    if len(content.strip()) < 50:
        return True

    # Conteúdo promocional óbvio
    promo_flags = [
        "sponsored", "advertisement", "press release",
        "promo code", "use code", "discount", "giveaway",
        "win free", "airdrop claim",
    ]
    if any(flag in text for flag in promo_flags):
        return True

    # Apenas price action sem análise
    price_only_flags = ["price today", "price prediction", "will it go up", "moon soon"]
    if any(flag in text for flag in price_only_flags) and len(content) < 200:
        return True

    return False


# =============================================================================
# Deduplicação
# =============================================================================

def deduplicate(signals: list[dict], existing_hashes: set[str]) -> tuple[list[dict], set[str]]:
    """
    Remove duplicatas dentro do batch e contra hashes já conhecidos (Supabase).

    Retorna (sinais_únicos, hashes_vistos_neste_batch).
    """
    seen_in_batch: set[str] = set()
    unique: list[dict]      = []

    for sig in signals:
        h = sig.get("content_hash", "")
        if not h:
            from agents.research_engine.collector import content_hash
            h = content_hash(sig.get("content", ""))
            sig["content_hash"] = h

        if h in existing_hashes or h in seen_in_batch:
            sig["is_duplicate"] = True
        else:
            sig["is_duplicate"] = False
            seen_in_batch.add(h)
            unique.append(sig)

    duplicates = len(signals) - len(unique)
    if duplicates:
        logger.info(f"[curator] {duplicates} duplicatas removidas de {len(signals)} sinais")

    return unique, seen_in_batch


# =============================================================================
# Curadoria principal
# =============================================================================

def curate(signals: list[dict], existing_hashes: set[str]) -> list[dict]:
    """
    Pipeline completo de curadoria sem LLM:
      1. Filtra baixa qualidade
      2. Deduplica
      3. Calcula score final
      4. Ordena por score
      5. Retorna os top MAX_CURATED_PER_CYCLE sinais com is_curated=True

    signals: saída bruta do collector.py
    existing_hashes: set de hashes já no Supabase (para dedup cross-ciclo)
    """
    # ── 1. Filtro de baixa qualidade ─────────────────────────────────────────
    pre_filter = len(signals)
    signals    = [s for s in signals if not _is_low_quality(s)]
    logger.info(f"[curator] Filtro qualidade: {pre_filter} → {len(signals)} sinais")

    # ── 2. Deduplicação ───────────────────────────────────────────────────────
    signals, _ = deduplicate(signals, existing_hashes)

    # ── 3. Score final ────────────────────────────────────────────────────────
    for sig in signals:
        final = _compute_final_score(sig)
        sig["relevance_score"] = int(round(final))
        sig["is_curated"]      = (final >= MIN_SCORE_TO_CURATE)

    # ── 4. Ordenar por score ──────────────────────────────────────────────────
    signals.sort(key=lambda s: s.get("relevance_score", 0), reverse=True)

    # ── 5. Limitar volume ─────────────────────────────────────────────────────
    curated = [s for s in signals if s.get("is_curated")][:MAX_CURATED_PER_CYCLE]
    rest    = [s for s in signals if not s.get("is_curated")]

    result = curated + rest
    n_curated = len(curated)

    logger.info(
        f"[curator] Curadoria concluída — "
        f"{n_curated} sinais curados (score ≥ {MIN_SCORE_TO_CURATE}) | "
        f"prontos para agenda (score ≥ {MIN_SCORE_FOR_AGENDA}): "
        f"{sum(1 for s in curated if s.get('relevance_score',0) >= MIN_SCORE_FOR_AGENDA)}"
    )

    return result


def get_top_for_agenda(curated_signals: list[dict], n: int = 15) -> list[dict]:
    """
    Seleciona os melhores sinais para geração de agenda semanal.
    Garante diversidade de pillars (máx 4 por pillar).
    """
    pillar_budget: dict[str, int] = {
        "infrastructure":  4,
        "inclusion":       4,
        "education":       4,
        "future_vision":   4,
        # Coluna Exame
        "leadership":      4,
        "esg":             4,
        "finance_markets": 4,
    }

    selected  = []
    remaining = sorted(
        [s for s in curated_signals if s.get("relevance_score", 0) >= MIN_SCORE_FOR_AGENDA],
        key=lambda s: s.get("relevance_score", 0),
        reverse=True,
    )

    for sig in remaining:
        if len(selected) >= n:
            break
        pillar = sig.get("pillar", "infrastructure")
        if pillar_budget.get(pillar, 0) > 0:
            selected.append(sig)
            pillar_budget[pillar] = pillar_budget.get(pillar, 0) - 1

    # Se ainda precisar de mais, pegar sem restrição de pillar
    if len(selected) < n:
        used_hashes = {s["content_hash"] for s in selected}
        for sig in remaining:
            if len(selected) >= n:
                break
            if sig["content_hash"] not in used_hashes:
                selected.append(sig)

    logger.info(f"[curator] get_top_for_agenda: {len(selected)} sinais selecionados")
    return selected


def format_signals_summary(signals: list[dict], max_chars: int = 4000) -> str:
    """
    Formata sinais para injetar em prompts de geração de conteúdo.
    Compacto — apenas o essencial para o LLM.
    """
    lines = []
    for s in signals:
        pillar  = s.get("pillar", "?")
        score   = s.get("relevance_score", "?")
        source  = s.get("source_name", "?")
        title   = s.get("title", "")
        insight = s.get("key_insight", "")
        content = s.get("content", "")[:150]

        line = f"• [{pillar.upper()} | {score}/10 | {source}] {title}"
        if insight:
            line += f" — {insight}"
        elif content:
            line += f" — {content}"
        lines.append(line)

    summary = "\n".join(lines)
    return summary[:max_chars]
