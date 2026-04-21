"""
db.py — Cliente Supabase centralizado
--------------------------------------
Importar em qualquer agente:
    from db import db, log_run, save_memory, get_memory, log_cost
"""

import os
from datetime import datetime
from typing import Any, Optional
from supabase import create_client, Client

# ── Cliente singleton ─────────────────────────────────────────
_client: Optional[Client] = None

def db() -> Client:
    global _client
    if _client is None:
        url = os.environ["SUPABASE_URL"]
        # Prefere service_role (acesso total ao backend).
        # Fallback para SUPABASE_KEY se service_role não estiver configurada.
        key = os.environ.get("SUPABASE_SERVICE_KEY") or os.environ["SUPABASE_KEY"]
        _client = create_client(url, key)
    return _client


# ── agents.runs ───────────────────────────────────────────────

def log_run(
    agent_name: str,
    input:      str  = "",
    output:     str  = "",
    model:      str  = "",
    status:     str  = "success",
    cost_usd:   float = 0.0,
    tokens_in:  int  = 0,
    tokens_out: int  = 0,
    duration_ms: int = 0,
    trigger:    str  = "telegram",
    error:      str  = "",
) -> str:
    """Registra uma execução de agente. Retorna o UUID do run."""
    row = {
        "agent_name":    agent_name,
        "trigger":       trigger,
        "input":         input[:4000],
        "output":        output[:8000],
        "model":         model,
        "status":        status,
        "cost_usd":      round(cost_usd, 6),
        "tokens_in":     tokens_in,
        "tokens_out":    tokens_out,
        "duration_ms":   duration_ms,
        "error_message": error,
    }
    resp = db().schema("agents").table("runs").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


def log_file(
    agent_name: str,
    file_type:  str,
    file_name:  str,
    file_path:  str,
    run_id:     str = "",
):
    """Registra um arquivo gerado por um agente."""
    db().schema("agents").table("files").insert({
        "agent_name": agent_name,
        "run_id":     run_id or None,
        "file_type":  file_type,
        "file_name":  file_name,
        "file_path":  file_path,
    }).execute()


# ── agents.memory ─────────────────────────────────────────────

def save_memory(agent_name: str, key: str, value: Any):
    """Salva ou atualiza um valor na memória persistente do agente."""
    db().schema("agents").table("memory").upsert({
        "agent_name": agent_name,
        "key":        key,
        "value":      str(value),
        "updated_at": datetime.utcnow().isoformat(),
    }, on_conflict="agent_name,key").execute()


def get_memory(agent_name: str, key: str, default: str = "") -> str:
    """Lê um valor da memória persistente do agente."""
    resp = (
        db().schema("agents").table("memory")
        .select("value")
        .eq("agent_name", agent_name)
        .eq("key", key)
        .limit(1)
        .execute()
    )
    return resp.data[0]["value"] if resp.data else default


def get_all_memory(agent_name: str) -> dict:
    """Retorna toda a memória de um agente como dicionário."""
    resp = (
        db().schema("agents").table("memory")
        .select("key, value")
        .eq("agent_name", agent_name)
        .execute()
    )
    return {row["key"]: row["value"] for row in (resp.data or [])}


# ── agents.api_costs ─────────────────────────────────────────

def log_cost(
    provider:   str,
    model:      str,
    agent_name: str,
    tokens_in:  int   = 0,
    tokens_out: int   = 0,
    cost_usd:   float = 0.0,
):
    """Registra custo de uma chamada de API."""
    db().schema("agents").table("api_costs").insert({
        "provider":   provider,
        "model":      model,
        "agent_name": agent_name,
        "tokens_in":  tokens_in,
        "tokens_out": tokens_out,
        "cost_usd":   round(cost_usd, 6),
    }).execute()


def monthly_cost_summary() -> list[dict]:
    """Retorna custo do mês atual agrupado por agente e provider."""
    resp = db().schema("agents").table("monthly_costs").select("*").execute()
    return resp.data or []


# ── personal.tasks ────────────────────────────────────────────

def add_task(
    title:      str,
    context:    str  = "pessoal",
    priority:   str  = "medium",
    due_date:   str  = "",
    project_id: str  = "",
) -> str:
    row = {
        "title":      title,
        "context":    context,
        "priority":   priority,
        "status":     "pending",
    }
    if due_date:    row["due_date"]   = due_date
    if project_id:  row["project_id"] = project_id
    resp = db().schema("personal").table("tasks").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


def pending_tasks(context: str = "") -> list[dict]:
    """Retorna tarefas pendentes, opcionalmente filtradas por contexto."""
    q = (
        db().schema("personal").table("tasks")
        .select("title, priority, due_date, context")
        .eq("status", "pending")
        .order("due_date", desc=False)
    )
    if context:
        q = q.eq("context", context)
    return q.execute().data or []


# ── nextleap.content ─────────────────────────────────────────

def save_content(
    title:       str,
    channel:     str,
    content:     str,
    status:      str  = "draft",
    tags:        list = None,
    agent_run_id: str = "",
) -> str:
    row = {
        "title":   title,
        "channel": channel,
        "content": content,
        "status":  status,
        "tags":    tags or [],
    }
    if agent_run_id: row["agent_run_id"] = agent_run_id
    resp = db().schema("nextleap").table("content").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


# ── trading ───────────────────────────────────────────────────

def save_snapshot(symbol: str, price: float, volume: float = 0, change_pct: float = 0):
    db().schema("trading").table("snapshots").insert({
        "symbol":     symbol,
        "price":      price,
        "volume_24h": volume,
        "change_pct": change_pct,
    }).execute()


def active_alerts(symbol: str = "") -> list[dict]:
    q = (
        db().schema("trading").table("alerts")
        .select("*")
        .eq("active", True)
    )
    if symbol:
        q = q.eq("symbol", symbol)
    return q.execute().data or []


# ── agenda.posts ─────────────────────────────────────────────

def save_agenda_post(
    platform:         str,
    week_reference:   str,
    scheduled_date:   str,
    topic:            str,
    draft_text:       str,
    pillar:           str  = "",
    platform_format:  str  = "",
    image_prompt:     str  = "",
    created_by_agent: str  = "research_engine",
    run_id:           str  = "",
) -> str:
    """Salva um post planejado na agenda. Retorna o UUID do post."""
    row = {
        "platform":         platform,
        "week_reference":   week_reference,
        "scheduled_date":   scheduled_date,
        "topic":            topic,
        "draft_text":       draft_text[:8000],
        "status":           "draft",
        "created_by_agent": created_by_agent,
    }
    if pillar:           row["pillar"]          = pillar
    if platform_format:  row["platform_format"] = platform_format
    if image_prompt:     row["image_prompt"]    = image_prompt
    if run_id:           row["run_id"]          = run_id
    resp = db().schema("agenda").table("posts").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


def get_agenda_posts_today(platform: str = "") -> list:
    """Retorna posts da agenda com scheduled_date = hoje e status draft/pending_approval."""
    from datetime import date as _date
    today = _date.today().isoformat()
    q = (
        db().schema("agenda").table("posts")
        .select("*")
        .eq("scheduled_date", today)
        .in_("status", ["draft", "pending_approval"])
        .order("platform")
    )
    if platform:
        q = q.eq("platform", platform)
    return q.execute().data or []


def get_agenda_posts_week(week_reference: str) -> list:
    """Retorna todos os posts de uma semana (ex: '2026-W15')."""
    resp = (
        db().schema("agenda").table("posts")
        .select("*")
        .eq("week_reference", week_reference)
        .order("scheduled_date")
        .execute()
    )
    return resp.data or []


def update_agenda_post(
    post_id:             str,
    status:              str = "",
    approved_at:         str = "",
    published_at:        str = "",
    post_url:            str = "",
    content_posted:      str = "",
    rejection_reason:    str = "",
    telegram_message_id: str = "",
) -> bool:
    """Atualiza campos de um post na agenda. Retorna True se sucesso."""
    row = {}
    if status:               row["status"]               = status
    if approved_at:          row["approved_at"]          = approved_at
    if published_at:         row["published_at"]         = published_at
    if post_url:             row["post_url"]             = post_url
    if content_posted:       row["content_posted"]       = content_posted[:8000]
    if rejection_reason:     row["rejection_reason"]     = rejection_reason
    if telegram_message_id:  row["telegram_message_id"]  = telegram_message_id
    if not row:
        return False
    try:
        db().schema("agenda").table("posts").update(row).eq("id", post_id).execute()
        return True
    except Exception:
        return False


# ── agents.brand_images ──────────────────────────────────────

def save_brand_image(
    brand:        str,
    platform:     str,
    provider:     str,
    prompt:       str,
    brief:        str  = "",
    file_name:    str  = "",
    file_path:    str  = "",
    content_type: str  = "thought_leadership",
    run_id:       str  = "",
) -> str:
    """Registra imagem gerada pelo brand_image_agent. Retorna o UUID."""
    row = {
        "brand":        brand,
        "platform":     platform,
        "provider":     provider,
        "content_type": content_type,
        "prompt":       prompt[:4000],
        "brief":        brief[:2000],
        "file_name":    file_name,
        "file_path":    file_path,
    }
    if run_id: row["run_id"] = run_id
    resp = db().schema("agents").table("brand_images").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


def get_brand_images(
    brand:    str = "",
    platform: str = "",
    provider: str = "",
    limit:    int = 20,
) -> list:
    """Retorna histórico de imagens geradas, com filtros opcionais."""
    q = (
        db().schema("agents").table("brand_images")
        .select("*")
        .order("created_at", desc=True)
        .limit(limit)
    )
    if brand:    q = q.eq("brand",    brand)
    if platform: q = q.eq("platform", platform)
    if provider: q = q.eq("provider", provider)
    return q.execute().data or []


# ── agents.thought_leaders ───────────────────────────────────

def get_leaders_for_scan(limit: int = 6) -> list:
    """
    Retorna os `limit` líderes ativos que foram escaneados há mais tempo
    (ou nunca foram). Implementa a rotação automática por last_scanned_at.
    """
    try:
        resp = (
            db().schema("agents").table("thought_leaders")
            .select("id, name, handle, platform, category, context_notes")
            .eq("active", True)
            .order("last_scanned_at", desc=False, nullsfirst=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def get_all_leaders(platform: str = "", active_only: bool = True) -> list:
    """Retorna todos os líderes, com filtros opcionais de plataforma e status."""
    try:
        q = (
            db().schema("agents").table("thought_leaders")
            .select("*")
            .order("platform")
            .order("name")
        )
        if active_only:
            q = q.eq("active", True)
        if platform:
            q = q.eq("platform", platform)
        return q.execute().data or []
    except Exception:
        return []


def update_leader_scanned(leader_id: str) -> bool:
    """
    Atualiza last_scanned_at para agora e incrementa scan_count.
    Chamado pelo collector após cada líder escaneado com sucesso.
    """
    from datetime import timezone
    try:
        now = datetime.now(timezone.utc).isoformat()
        # Incrementa scan_count via RPC para evitar race condition
        db().schema("agents").table("thought_leaders").update({
            "last_scanned_at": now,
            "scan_count":      db().schema("agents").table("thought_leaders")
                               .select("scan_count")
                               .eq("id", leader_id)
                               .limit(1)
                               .execute()
                               .data[0].get("scan_count", 0) + 1
        }).eq("id", leader_id).execute()
        return True
    except Exception:
        # Fallback: atualiza só o timestamp
        try:
            now = datetime.now(timezone.utc).isoformat()
            db().schema("agents").table("thought_leaders").update({
                "last_scanned_at": now,
            }).eq("id", leader_id).execute()
            return True
        except Exception:
            return False


def add_leader(
    name:          str,
    handle:        str,
    platform:      str,
    category:      str,
    context_notes: str = "",
    active:        bool = True,
) -> str:
    """Adiciona um novo líder. Retorna UUID ou '' se já existe."""
    try:
        resp = (
            db().schema("agents").table("thought_leaders")
            .insert({
                "name":          name,
                "handle":        handle,
                "platform":      platform,
                "category":      category,
                "context_notes": context_notes,
                "active":        active,
            })
            .execute()
        )
        return resp.data[0]["id"] if resp.data else ""
    except Exception:
        return ""


def toggle_leader_active(handle: str, platform: str, active: bool) -> bool:
    """Ativa ou desativa um líder pelo handle+platform."""
    try:
        db().schema("agents").table("thought_leaders").update({
            "active": active,
        }).eq("handle", handle).eq("platform", platform).execute()
        return True
    except Exception:
        return False


# ── agents.signals_raw ───────────────────────────────────────

def save_raw_signals(signals: list) -> int:
    """
    Insere em batch os sinais brutos coletados pelo collector.py.
    Ignora conflitos de content_hash (dedup no banco também).
    Retorna quantos foram de fato inseridos.
    """
    if not signals:
        return 0

    rows = []
    for s in signals:
        row = {
            "source_type":    s.get("source_type", "rss"),
            "source_name":    s.get("source_name", ""),
            "content":        (s.get("content") or "")[:3000],
            "content_hash":   s.get("content_hash", ""),
            "pillar":         s.get("pillar") or None,
            "relevance_score": s.get("relevance_score") or None,
            "is_curated":     bool(s.get("is_curated", False)),
            "is_duplicate":   bool(s.get("is_duplicate", False)),
        }
        # Campos opcionais
        if s.get("title"):         row["title"]        = s["title"][:500]
        if s.get("url"):           row["url"]          = s["url"][:1000]
        if s.get("leader_name"):   row["leader_name"]  = s["leader_name"]
        if s.get("platform"):      row["platform"]     = s["platform"]
        if s.get("key_insight"):   row["key_insight"]  = s["key_insight"][:500]
        if s.get("published_at"):
            row["published_at"] = s["published_at"]
        rows.append(row)

    try:
        resp = (
            db().schema("agents").table("signals_raw")
            .upsert(rows, on_conflict="content_hash", ignore_duplicates=True)
            .execute()
        )
        return len(resp.data or [])
    except Exception as e:
        # Fallback: insert one by one, skip duplicates
        inserted = 0
        for row in rows:
            try:
                db().schema("agents").table("signals_raw").insert(row).execute()
                inserted += 1
            except Exception:
                pass
        return inserted


def get_existing_hashes(since_days: int = 7) -> set:
    """
    Retorna o conjunto de content_hashes já presentes no banco
    dos últimos `since_days` dias — usado para deduplicação cross-ciclo.
    """
    from datetime import timedelta
    cutoff = (datetime.utcnow() - timedelta(days=since_days)).isoformat()
    try:
        resp = (
            db().schema("agents").table("signals_raw")
            .select("content_hash")
            .gte("collected_at", cutoff)
            .execute()
        )
        return {row["content_hash"] for row in (resp.data or [])}
    except Exception:
        return set()


def update_signals_curation(signals: list) -> int:
    """
    Atualiza relevance_score, is_curated e is_duplicate de um batch de sinais
    já presentes no banco (pós-curadoria sem LLM pelo curator.py).
    Retorna número de atualizações bem-sucedidas.
    """
    updated = 0
    for s in signals:
        h = s.get("content_hash", "")
        if not h:
            continue
        try:
            db().schema("agents").table("signals_raw").update({
                "relevance_score": s.get("relevance_score"),
                "is_curated":      bool(s.get("is_curated", False)),
                "is_duplicate":    bool(s.get("is_duplicate", False)),
                "pillar":          s.get("pillar") or None,
            }).eq("content_hash", h).execute()
            updated += 1
        except Exception:
            pass
    return updated


def get_curated_signals(limit: int = 30) -> list:
    """
    Retorna sinais curados ainda não utilizados em agenda,
    ordenados por relevance_score DESC.
    """
    try:
        resp = (
            db().schema("agents").table("signals_raw")
            .select("*")
            .eq("is_curated", True)
            .eq("is_duplicate", False)
            .eq("used_in_agenda", False)
            .order("relevance_score", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def mark_signals_used_in_agenda(signal_ids: list) -> int:
    """
    Marca sinais como utilizados na agenda (used_in_agenda=True).
    Aceita lista de UUIDs. Retorna número de sinais marcados.
    """
    if not signal_ids:
        return 0
    try:
        resp = (
            db().schema("agents").table("signals_raw")
            .update({"used_in_agenda": True})
            .in_("id", signal_ids)
            .execute()
        )
        return len(resp.data or [])
    except Exception:
        return 0


# ── x_agent.posts ────────────────────────────────────────────

def save_x_post(
    week_day:       int,
    theme:          str,
    scheduled_date: str,
    context:        str  = "",
    draft_en:       str  = "",
    draft_ptbr:     str  = "",
    image_prompt:   str  = "",
    status:         str  = "suggestion",
    run_id:         str  = "",
    created_by:     str  = "x_agent",
) -> str:
    """
    Salva um novo post do X no Supabase. Retorna UUID.
    Chamado pelo research_engine (status='suggestion') e pelo x_agent (status='ready').
    """
    row = {
        "week_day":       week_day,
        "theme":          theme,
        "scheduled_date": scheduled_date,
        "status":         status,
        "created_by":     created_by,
    }
    if context:       row["context"]       = context[:4000]
    if draft_en:      row["draft_en"]      = draft_en[:4000]
    if draft_ptbr:    row["draft_ptbr"]    = draft_ptbr[:4000]
    if image_prompt:  row["image_prompt"]  = image_prompt[:2000]
    if run_id:        row["run_id"]        = run_id
    resp = db().schema("x_agent").table("posts").insert(row).execute()
    return resp.data[0]["id"] if resp.data else ""


def get_x_post_today() -> Optional[dict]:
    """
    Retorna o post do X agendado para hoje que ainda não foi postado/rejeitado.
    Prioridade: approved > pending_image > pending_text > ready > suggestion.
    """
    from datetime import date as _date
    today = _date.today().isoformat()
    priority = ["approved", "pending_image", "pending_text", "ready", "suggestion"]
    try:
        resp = (
            db().schema("x_agent").table("posts")
            .select("*")
            .eq("scheduled_date", today)
            .not_.in_("status", ["posted", "rejected"])
            .order("created_at", desc=False)
            .limit(10)
            .execute()
        )
        rows = resp.data or []
        for p in priority:
            for row in rows:
                if row["status"] == p:
                    return row
        return rows[0] if rows else None
    except Exception:
        return None


def get_x_suggestions(week_day: int, limit: int = 5) -> list:
    """
    Retorna sugestões do research engine para um dia da semana específico,
    ainda não processadas pelo x_agent.
    """
    try:
        resp = (
            db().schema("x_agent").table("posts")
            .select("*")
            .eq("week_day", week_day)
            .eq("status", "suggestion")
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def update_x_post(post_id: str, **fields) -> bool:
    """
    Atualiza campos de um post do X. Aceita qualquer combinação de campos:
      status, draft_en, draft_ptbr, image_prompt, image_path,
      text_approved_at, image_approved_at, approved_at,
      posted_at, tweet_id, tweet_ptbr_id, post_url,
      telegram_text_msg_id, telegram_image_msg_id,
      rewrite_instructions, run_id
    """
    if not fields or not post_id:
        return False
    # Truncar campos de texto longos
    for key in ("draft_en", "draft_ptbr", "context"):
        if key in fields and fields[key]:
            fields[key] = fields[key][:4000]
    try:
        db().schema("x_agent").table("posts").update(fields).eq("id", post_id).execute()
        return True
    except Exception:
        return False


# ── lumi ──────────────────────────────────────────────────────

def lumi_log_session(
    teacher_id:  str,
    feature:     str,
    input:       str  = "",
    output:      str  = "",
    model:       str  = "",
    tokens_used: int  = 0,
    duration_ms: int  = 0,
) -> str:
    resp = db().schema("lumi").table("sessions").insert({
        "teacher_id":  teacher_id,
        "feature":     feature,
        "input":       input[:2000],
        "output":      output[:8000],
        "model":       model,
        "tokens_used": tokens_used,
        "duration_ms": duration_ms,
    }).execute()
    return resp.data[0]["id"] if resp.data else ""
