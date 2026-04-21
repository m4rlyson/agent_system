"""
x_agent/database.py — SQLite persistence for the X content agent.

Stores the strategic content calendar defined in the official X voice document
for Márlyson Silva. Used as a fallback when the hourly research cycle finds
insufficient market signals.
"""

import os
import sqlite3
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

# ── DB path ───────────────────────────────────────────────────────────────────

def get_db_path() -> str:
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data_dir = os.path.join(base, "data")
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "x_agent.db")


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(get_db_path(), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


# ── Schema ────────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_calendar (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    week          INTEGER NOT NULL,
    day_of_week   TEXT    NOT NULL,
    pillar        TEXT    NOT NULL,
    theme         TEXT    NOT NULL,
    content_en    TEXT    NOT NULL,
    content_pt    TEXT,
    used          INTEGER NOT NULL DEFAULT 0,
    used_at       TEXT,
    created_at    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calendar_day    ON content_calendar(day_of_week, used);
CREATE INDEX IF NOT EXISTS idx_calendar_pillar ON content_calendar(pillar, used);
"""


def ensure_schema():
    with _conn() as con:
        for stmt in SCHEMA.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                con.execute(stmt)
    # Run incremental migrations after base schema exists
    _migrate_schema()


# ── Incremental migrations ────────────────────────────────────────────────────

def _column_exists(con: sqlite3.Connection, table: str, column: str) -> bool:
    rows = con.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def _migrate_schema():
    """
    Safe incremental migrations — each checked before applying.
    Idempotent: safe to call on every startup.
    """
    with _conn() as con:
        # v2.1: add X posting columns to content_calendar
        if not _column_exists(con, "content_calendar", "posted_to_x"):
            con.execute(
                "ALTER TABLE content_calendar ADD COLUMN posted_to_x INTEGER DEFAULT 0"
            )
            logger.info("[x_db] Migration: content_calendar.posted_to_x added")

        if not _column_exists(con, "content_calendar", "x_tweet_id"):
            con.execute(
                "ALTER TABLE content_calendar ADD COLUMN x_tweet_id TEXT"
            )
            logger.info("[x_db] Migration: content_calendar.x_tweet_id added")

        # v2.1: x_posts analytics table
        con.execute("""
            CREATE TABLE IF NOT EXISTS x_posts (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                calendar_id      INTEGER,
                tweet_id         TEXT NOT NULL,
                content          TEXT NOT NULL,
                pillar           TEXT,
                posted_at        TEXT NOT NULL,
                is_thread_part   INTEGER DEFAULT 0,
                thread_root_id   TEXT,
                source           TEXT
            )
        """)
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_x_posts_calendar "
            "ON x_posts(calendar_id)"
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_x_posts_root "
            "ON x_posts(thread_root_id)"
        )


# ── Strategic content calendar ────────────────────────────────────────────────
# Source: Official X Voice & Positioning Document for Márlyson Silva
# Arquétipo: O Arquiteto da Infraestrutura Financeira Global

CALENDAR_POSTS = [
    # ── WEEK 1 ──────────────────────────────────────────────────────────────
    {
        "week": 1,
        "day_of_week": "Monday",
        "pillar": "macro",
        "theme": "Stablecoins as infrastructure",
        "content_en": (
            "Stablecoins are not competing with crypto.\n"
            "They're competing with the global banking system's outdated infrastructure.\n"
            "That's a very different race."
        ),
        "content_pt": (
            "Stablecoins não competem com o mercado cripto.\n"
            "Elas competem com a infraestrutura ultrapassada do sistema bancário global.\n"
            "É uma corrida completamente diferente."
        ),
    },
    {
        "week": 1,
        "day_of_week": "Tuesday",
        "pillar": "education",
        "theme": "What a stablecoin actually is",
        "content_en": (
            "A stablecoin isn't an investment.\n"
            "It's a payment technology designed for predictability.\n"
            "The confusion between the two is costing people real opportunities."
        ),
        "content_pt": (
            "Stablecoin não é investimento.\n"
            "É tecnologia de pagamento feita para previsibilidade.\n"
            "A confusão entre os dois está custando oportunidades reais."
        ),
    },
    {
        "week": 1,
        "day_of_week": "Wednesday",
        "pillar": "behind_scenes",
        "theme": "Cost of international remittances",
        "content_en": (
            "Moving money between emerging markets is still expensive.\n"
            "Not because of technology — because of trust barriers.\n"
            "Solving trust at scale is the real infrastructure challenge."
        ),
        "content_pt": (
            "Enviar dinheiro entre mercados emergentes ainda é caro.\n"
            "Não por falta de tecnologia — por barreiras de confiança.\n"
            "Resolver confiança em escala é o verdadeiro desafio de infraestrutura."
        ),
    },
    {
        "week": 1,
        "day_of_week": "Thursday",
        "pillar": "conviction",
        "theme": "Financial inclusion as the real opportunity",
        "content_en": (
            "The biggest fintech opportunity isn't serving the wealthy better.\n"
            "It's making financial access universal.\n"
            "Everything else is optimization. This is transformation."
        ),
        "content_pt": (
            "A maior oportunidade da fintech não é servir melhor os ricos.\n"
            "É tornar o acesso financeiro universal.\n"
            "Todo o resto é otimização. Isso é transformação."
        ),
    },
    {
        "week": 1,
        "day_of_week": "Friday",
        "pillar": "future",
        "theme": "2026 as the infrastructure inflection point",
        "content_en": (
            "2026 won't be about crypto adoption.\n"
            "It will be about infrastructure adoption.\n"
            "The market is finally asking the right question."
        ),
        "content_pt": (
            "2026 não será sobre adoção de cripto.\n"
            "Será sobre adoção de infraestrutura.\n"
            "O mercado finalmente está fazendo a pergunta certa."
        ),
    },
    {
        "week": 1,
        "day_of_week": "Thread",
        "pillar": "thread",
        "theme": "Why Latin America will lead stablecoin adoption",
        "content_en": (
            "Thread: Why Latin America will lead stablecoin adoption\n\n"
            "1/ Latin America processes over $100B in remittances annually.\n"
            "The infrastructure that handles this was built for a different era.\n\n"
            "2/ Currency volatility in LatAm isn't a problem to be managed.\n"
            "It's the primary reason stablecoins have real utility here.\n\n"
            "3/ The region has mobile-first populations who bypassed legacy banking.\n"
            "They're not switching systems — they're building new ones.\n\n"
            "4/ Regulatory frameworks in Brazil, Mexico and Argentina are\n"
            "becoming clearer faster than most markets expect.\n\n"
            "5/ LatAm won't follow the global stablecoin narrative.\n"
            "It will create it."
        ),
        "content_pt": None,
    },
    # ── WEEK 2 ──────────────────────────────────────────────────────────────
    {
        "week": 2,
        "day_of_week": "Monday",
        "pillar": "macro",
        "theme": "Programmable money",
        "content_en": (
            "Money is becoming programmable.\n"
            "That changes everything about global finance.\n"
            "Not gradually — structurally."
        ),
        "content_pt": (
            "O dinheiro está se tornando programável.\n"
            "Isso muda tudo no sistema financeiro global.\n"
            "Não gradualmente — estruturalmente."
        ),
    },
    {
        "week": 2,
        "day_of_week": "Tuesday",
        "pillar": "education",
        "theme": "Stablecoins replace friction, not banks",
        "content_en": (
            "Stablecoins don't replace banks.\n"
            "They replace friction.\n"
            "Banks that understand this will survive. The rest won't."
        ),
        "content_pt": (
            "Stablecoins não substituem bancos.\n"
            "Elas substituem a fricção.\n"
            "Os bancos que entenderem isso sobreviverão. Os demais, não."
        ),
    },
    {
        "week": 2,
        "day_of_week": "Wednesday",
        "pillar": "behind_scenes",
        "theme": "The real challenge is regulatory alignment",
        "content_en": (
            "The hardest part of cross-border finance isn't moving money.\n"
            "It's aligning regulations.\n"
            "Technology solved the technical problem years ago."
        ),
        "content_pt": (
            "A parte mais difícil do financeiro global não é mover dinheiro.\n"
            "É alinhar regulações.\n"
            "A tecnologia resolveu o problema técnico anos atrás."
        ),
    },
    {
        "week": 2,
        "day_of_week": "Thursday",
        "pillar": "conviction",
        "theme": "Financial exclusion is an infrastructure failure",
        "content_en": (
            "Financial exclusion is not a market failure.\n"
            "It's an infrastructure failure.\n"
            "And infrastructure problems have infrastructure solutions."
        ),
        "content_pt": (
            "Exclusão financeira não é falha de mercado.\n"
            "É falha de infraestrutura.\n"
            "E problemas de infraestrutura têm soluções de infraestrutura."
        ),
    },
    {
        "week": 2,
        "day_of_week": "Friday",
        "pillar": "future",
        "theme": "The word unbanked shouldn't exist by 2030",
        "content_en": (
            "The word 'unbanked' shouldn't exist by 2030.\n"
            "That's the only metric that matters.\n"
            "Everything else is noise."
        ),
        "content_pt": (
            "A palavra 'desbancarizado' não deveria existir em 2030.\n"
            "Esse é o único indicador que importa.\n"
            "Todo o resto é ruído."
        ),
    },
    {
        "week": 2,
        "day_of_week": "Thread",
        "pillar": "thread",
        "theme": "The real role of stablecoins in emerging markets",
        "content_en": (
            "Thread: The real role of stablecoins in emerging markets\n\n"
            "1/ Most stablecoin narratives are written from a US/EU perspective.\n"
            "That perspective misses the point entirely.\n\n"
            "2/ In emerging markets, stablecoins solve a different problem:\n"
            "not 'how to hold value' but 'how to move value without losing it to friction'.\n\n"
            "3/ A Brazilian exporter, a Nigerian contractor, a Colombian freelancer —\n"
            "they all share the same infrastructure problem.\n"
            "Stablecoins give them a shared infrastructure solution.\n\n"
            "4/ This isn't speculative. It's already happening.\n"
            "The transaction volume data in LatAm tells the real story.\n\n"
            "5/ The future of stablecoins won't be decided in Silicon Valley.\n"
            "It will be decided in the markets where the problem is most urgent."
        ),
        "content_pt": None,
    },
]


# ── CRUD functions ────────────────────────────────────────────────────────────

def seed_calendar(posts: list) -> int:
    """Seed calendar posts. Idempotent — skips if table already has rows. Returns count inserted."""
    with _conn() as con:
        count = con.execute("SELECT COUNT(*) FROM content_calendar").fetchone()[0]
        if count > 0:
            logger.debug(f"Calendar already seeded ({count} rows). Skipping.")
            return 0

        now = datetime.now(timezone.utc).isoformat()
        rows = [
            (
                p["week"], p["day_of_week"], p["pillar"], p["theme"],
                p["content_en"], p.get("content_pt"), 0, None, now,
            )
            for p in posts
        ]
        con.executemany(
            "INSERT INTO content_calendar "
            "(week, day_of_week, pillar, theme, content_en, content_pt, used, used_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        logger.info(f"Seeded {len(rows)} calendar posts.")
        return len(rows)


def get_post_for_today() -> Optional[dict]:
    """
    Return the best calendar post for today:
    1. Match today's day_of_week, prefer unused (used=0)
    2. If all used, return the oldest used for that day
    3. If no match for today's day (e.g. weekend), return any unused post
    4. Final fallback: any post (oldest by id)
    """
    today = datetime.now(timezone.utc).strftime("%A")  # e.g. "Monday"
    with _conn() as con:
        # Try: today's day, unused
        row = con.execute(
            "SELECT * FROM content_calendar WHERE day_of_week=? AND used=0 ORDER BY id LIMIT 1",
            (today,),
        ).fetchone()
        if row:
            return dict(row)

        # Try: today's day, oldest used (cycle)
        row = con.execute(
            "SELECT * FROM content_calendar WHERE day_of_week=? ORDER BY used_at ASC LIMIT 1",
            (today,),
        ).fetchone()
        if row:
            return dict(row)

        # Try: any unused post
        row = con.execute(
            "SELECT * FROM content_calendar WHERE used=0 ORDER BY id LIMIT 1"
        ).fetchone()
        if row:
            return dict(row)

        # Final fallback: oldest by id
        row = con.execute(
            "SELECT * FROM content_calendar ORDER BY id LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


def mark_post_used(post_id: int):
    """Mark a calendar post as used."""
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as con:
        con.execute(
            "UPDATE content_calendar SET used=1, used_at=? WHERE id=?",
            (now, post_id),
        )


def reset_used_flags():
    """Reset all posts to unused — allows the calendar to cycle again."""
    with _conn() as con:
        con.execute("UPDATE content_calendar SET used=0, used_at=NULL")
    logger.info("Calendar reset — all posts marked as unused.")


def get_calendar_summary() -> str:
    """Return a Telegram-formatted summary of all calendar posts."""
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM content_calendar ORDER BY week, id"
        ).fetchall()

    if not rows:
        return "📅 Content calendar is empty. Run seed first."

    pillar_icons = {
        "macro":        "🌐",
        "education":    "📖",
        "behind_scenes":"🔧",
        "conviction":   "💡",
        "future":       "🔮",
        "thread":       "🧵",
    }

    lines = ["📅 *X Content Calendar — Márlyson Silva*\n"]
    current_week = None
    for r in rows:
        if r["week"] != current_week:
            current_week = r["week"]
            lines.append(f"\n*— Week {current_week} —*")
        icon  = pillar_icons.get(r["pillar"], "•")
        used  = "✅" if r["used"] else "○"
        lines.append(
            f"{used} {icon} *{r['day_of_week']}* — {r['theme']}\n"
            f"   _{r['content_en'][:80].replace(chr(10), ' ')}…_"
        )

    unused_count = sum(1 for r in rows if not r["used"])
    posted_count = sum(1 for r in rows if r["posted_to_x"])
    lines.append(
        f"\n_{unused_count}/{len(rows)} posts remaining in cycle. "
        f"{posted_count} posted to X._"
    )
    return "\n".join(lines)


# ── X posting tracking ────────────────────────────────────────────────────────

def get_post_by_id(post_id: int) -> Optional[dict]:
    """Fetch a single content_calendar row by primary key."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM content_calendar WHERE id=?", (post_id,)
        ).fetchone()
        return dict(row) if row else None


def mark_post_posted_to_x(post_id: int, tweet_id: str):
    """
    Mark a calendar post as posted to X and record the root tweet ID.
    Called after successful X API posting.
    """
    with _conn() as con:
        con.execute(
            "UPDATE content_calendar SET posted_to_x=1, x_tweet_id=? WHERE id=?",
            (tweet_id, post_id),
        )
    logger.info(f"[x_db] Post {post_id} marked posted_to_x, tweet_id={tweet_id}")


def record_x_post(
    tweet_id: str,
    content: str,
    source: str,
    pillar: str = "",
    calendar_id: Optional[int] = None,
    is_thread_part: bool = False,
    thread_root_id: Optional[str] = None,
) -> int:
    """
    Insert an analytics row into x_posts for every tweet sent to X.
    source: 'calendar' | 'research'
    Returns the new row id.
    """
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as con:
        cur = con.execute(
            "INSERT INTO x_posts "
            "(calendar_id, tweet_id, content, pillar, posted_at, "
            " is_thread_part, thread_root_id, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                calendar_id,
                tweet_id,
                content,
                pillar,
                now,
                1 if is_thread_part else 0,
                thread_root_id,
                source,
            ),
        )
        return cur.lastrowid
