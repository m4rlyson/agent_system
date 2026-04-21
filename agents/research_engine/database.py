"""
research_engine/database.py — SQLite persistence for the Research Engine.

Tables
──────
research_cycles
    One row per full intelligence cycle (timestamp, leaders scanned, signal count).

signals
    Every extracted signal from every cycle — deduplicated by leader + insight hash.

monitor_posts
    Every individual post extracted by x_monitor cycles.

comments
    Suggested comments per post, with approval/skip status.

interactions
    Final record of what actually happened: commented, drafted content, etc.

Usage in agent.py
─────────────────
    from agents.research_engine.database import DB

    db = DB()                                # singleton-safe, auto-creates schema
    cycle_id = db.save_cycle(...)
    db.save_signals(cycle_id, signals)
    db.save_monitor_posts(posts)
    db.mark_commented(post_id, comment_text)
    db.get_stats(period="week")             # returns dict for Telegram status card
"""

import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "research_engine.db"


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def _ensure_schema(con: sqlite3.Connection) -> None:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS research_cycles (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp   TEXT    NOT NULL,
        cycle_type  TEXT    NOT NULL DEFAULT 'full',   -- 'full' | 'x_monitor' | 'quick'
        leaders     TEXT    NOT NULL DEFAULT '[]',      -- JSON list of names
        signal_count INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS signals (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        cycle_id        INTEGER REFERENCES research_cycles(id),
        leader_name     TEXT NOT NULL,
        handle          TEXT,
        platform        TEXT,
        pillar          TEXT,
        category        TEXT,
        post_summary    TEXT,
        key_insight     TEXT,
        relevance_score INTEGER,
        signal_type     TEXT,
        post_url_hint   TEXT,
        insight_hash    TEXT UNIQUE,           -- sha1(leader_name+key_insight) for dedup
        created_at      TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS monitor_posts (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        cycle_id         INTEGER REFERENCES research_cycles(id),
        leader           TEXT NOT NULL,
        handle           TEXT,
        category         TEXT,
        post_number      INTEGER,
        post_summary     TEXT,
        key_insight      TEXT,
        signal_type      TEXT,
        relevance_score  INTEGER,
        approximate_date TEXT,
        created_at       TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS comments (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        monitor_post_id INTEGER REFERENCES monitor_posts(id),
        leader          TEXT NOT NULL,
        handle          TEXT,
        suggested_text  TEXT NOT NULL,
        status          TEXT NOT NULL DEFAULT 'pending',  -- 'pending'|'used'|'skipped'
        used_at         TEXT,
        created_at      TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS interactions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        type        TEXT NOT NULL,   -- 'comment_used'|'post_drafted'|'brief_drafted'|'x_posted'
        ref_id      INTEGER,         -- FK to comments.id or signals.id
        platform    TEXT,
        leader      TEXT,
        handle      TEXT,
        content     TEXT,
        created_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE INDEX IF NOT EXISTS idx_signals_created    ON signals(created_at);
    CREATE INDEX IF NOT EXISTS idx_monitor_created    ON monitor_posts(created_at);
    CREATE INDEX IF NOT EXISTS idx_comments_status    ON comments(status);
    CREATE INDEX IF NOT EXISTS idx_interactions_type  ON interactions(type, created_at);
    """)
    con.commit()


class DB:
    """Thread-safe SQLite wrapper for the Research Engine."""

    def __init__(self):
        self._con = _conn()
        _ensure_schema(self._con)
        logger.info(f"[research_engine.db] Opened {DB_PATH}")

    # ── Cycles ────────────────────────────────────────────────────────────────

    def save_cycle(
        self,
        timestamp: str,
        cycle_type: str,
        leaders: list,
        signal_count: int,
    ) -> int:
        cur = self._con.execute(
            "INSERT INTO research_cycles (timestamp, cycle_type, leaders, signal_count) "
            "VALUES (?, ?, ?, ?)",
            (timestamp, cycle_type, json.dumps(leaders), signal_count),
        )
        self._con.commit()
        return cur.lastrowid

    # ── Signals ───────────────────────────────────────────────────────────────

    def save_signals(self, cycle_id: int, signals: list) -> int:
        """Insert signals, skipping duplicates (by insight_hash). Returns saved count."""
        saved = 0
        for s in signals:
            raw = (s.get("leader_name", "") + s.get("key_insight", "")).encode()
            h = hashlib.sha1(raw).hexdigest()
            try:
                self._con.execute(
                    """INSERT INTO signals
                       (cycle_id, leader_name, handle, platform, pillar, category,
                        post_summary, key_insight, relevance_score, signal_type,
                        post_url_hint, insight_hash)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        cycle_id,
                        s.get("leader_name", ""),
                        s.get("handle", ""),
                        s.get("platform", ""),
                        s.get("pillar", ""),
                        s.get("category", ""),
                        s.get("post_summary", ""),
                        s.get("key_insight", ""),
                        s.get("relevance_score", 0),
                        s.get("signal_type", ""),
                        s.get("post_url_hint", ""),
                        h,
                    ),
                )
                saved += 1
            except sqlite3.IntegrityError:
                pass  # duplicate insight — skip
        self._con.commit()
        return saved

    # ── Monitor posts ─────────────────────────────────────────────────────────

    def save_monitor_posts(self, cycle_id: int, posts: list) -> list[int]:
        """Insert monitor_posts rows. Returns list of inserted row IDs."""
        ids = []
        for p in posts:
            cur = self._con.execute(
                """INSERT INTO monitor_posts
                   (cycle_id, leader, handle, category, post_number,
                    post_summary, key_insight, signal_type, relevance_score, approximate_date)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    cycle_id,
                    p.get("leader", ""),
                    p.get("handle", ""),
                    p.get("category", ""),
                    p.get("post_number", 0),
                    p.get("post_summary", ""),
                    p.get("key_insight", ""),
                    p.get("signal_type", ""),
                    p.get("relevance_score", 0),
                    p.get("approximate_date", ""),
                ),
            )
            ids.append(cur.lastrowid)
        self._con.commit()
        return ids

    # ── Comments ──────────────────────────────────────────────────────────────

    def save_comment(
        self,
        monitor_post_id: int,
        leader: str,
        handle: str,
        suggested_text: str,
    ) -> int:
        cur = self._con.execute(
            "INSERT INTO comments (monitor_post_id, leader, handle, suggested_text) "
            "VALUES (?,?,?,?)",
            (monitor_post_id, leader, handle, suggested_text),
        )
        self._con.commit()
        return cur.lastrowid

    def mark_comment_used(self, comment_id: int, actual_text: Optional[str] = None) -> None:
        used_at = datetime.now(timezone.utc).isoformat()
        self._con.execute(
            "UPDATE comments SET status='used', used_at=? WHERE id=?",
            (used_at, comment_id),
        )
        if actual_text:
            self._con.execute(
                "INSERT INTO interactions (type, ref_id, leader, handle, content) "
                "SELECT 'comment_used', ?, leader, handle, ? FROM comments WHERE id=?",
                (comment_id, actual_text, comment_id),
            )
        self._con.commit()

    def mark_comment_skipped(self, comment_id: int) -> None:
        self._con.execute(
            "UPDATE comments SET status='skipped' WHERE id=?",
            (comment_id,),
        )
        self._con.commit()

    # ── Interactions ──────────────────────────────────────────────────────────

    def log_interaction(
        self,
        itype: str,
        platform: str = "",
        leader: str = "",
        handle: str = "",
        content: str = "",
        ref_id: int = 0,
    ) -> None:
        self._con.execute(
            "INSERT INTO interactions (type, ref_id, platform, leader, handle, content) "
            "VALUES (?,?,?,?,?,?)",
            (itype, ref_id or None, platform, leader, handle, content),
        )
        self._con.commit()

    # ── Stats ─────────────────────────────────────────────────────────────────

    def get_stats(self, period: str = "week") -> dict:
        """
        Return a stats dict for the given period: 'week' | 'month' | 'year' | 'all'.

        Shape:
        {
          "period": "week",
          "cycles":          int,
          "signals":         int,
          "unique_leaders":  int,
          "monitor_posts":   int,
          "comments_suggested": int,
          "comments_used":      int,
          "comments_skipped":   int,
          "top_leaders":     [{"leader": ..., "posts": ...}, ...],  # top 5
          "top_pillars":     [{"pillar": ..., "count": ...}, ...],
          "interactions_by_type": {"comment_used": int, "post_drafted": int, ...},
        }
        """
        now = datetime.now(timezone.utc)
        if period == "week":
            since = (now - timedelta(days=7)).isoformat()
        elif period == "month":
            since = (now - timedelta(days=30)).isoformat()
        elif period == "year":
            since = (now - timedelta(days=365)).isoformat()
        else:
            since = "2000-01-01T00:00:00"

        c = self._con

        cycles = c.execute(
            "SELECT COUNT(*) FROM research_cycles WHERE created_at >= ?", (since,)
        ).fetchone()[0]

        signals = c.execute(
            "SELECT COUNT(*) FROM signals WHERE created_at >= ?", (since,)
        ).fetchone()[0]

        unique_leaders = c.execute(
            "SELECT COUNT(DISTINCT leader_name) FROM signals WHERE created_at >= ?", (since,)
        ).fetchone()[0]

        monitor_posts = c.execute(
            "SELECT COUNT(*) FROM monitor_posts WHERE created_at >= ?", (since,)
        ).fetchone()[0]

        comments_suggested = c.execute(
            "SELECT COUNT(*) FROM comments WHERE created_at >= ?", (since,)
        ).fetchone()[0]

        comments_used = c.execute(
            "SELECT COUNT(*) FROM comments WHERE status='used' AND created_at >= ?", (since,)
        ).fetchone()[0]

        comments_skipped = c.execute(
            "SELECT COUNT(*) FROM comments WHERE status='skipped' AND created_at >= ?", (since,)
        ).fetchone()[0]

        top_leaders = [
            {"leader": r["leader_name"], "posts": r["cnt"]}
            for r in c.execute(
                "SELECT leader_name, COUNT(*) as cnt FROM signals "
                "WHERE created_at >= ? GROUP BY leader_name ORDER BY cnt DESC LIMIT 5",
                (since,),
            ).fetchall()
        ]

        top_pillars = [
            {"pillar": r["pillar"], "count": r["cnt"]}
            for r in c.execute(
                "SELECT pillar, COUNT(*) as cnt FROM signals "
                "WHERE created_at >= ? AND pillar != '' "
                "GROUP BY pillar ORDER BY cnt DESC",
                (since,),
            ).fetchall()
        ]

        interactions_raw = c.execute(
            "SELECT type, COUNT(*) as cnt FROM interactions "
            "WHERE created_at >= ? GROUP BY type",
            (since,),
        ).fetchall()
        interactions_by_type = {r["type"]: r["cnt"] for r in interactions_raw}

        return {
            "period":               period,
            "cycles":               cycles,
            "signals":              signals,
            "unique_leaders":       unique_leaders,
            "monitor_posts":        monitor_posts,
            "comments_suggested":   comments_suggested,
            "comments_used":        comments_used,
            "comments_skipped":     comments_skipped,
            "top_leaders":          top_leaders,
            "top_pillars":          top_pillars,
            "interactions_by_type": interactions_by_type,
        }

    def format_stats_message(self, period: str = "week") -> str:
        """Return a formatted Telegram-ready stats message."""
        s = self.get_stats(period)
        period_label = {"week": "Last 7 days", "month": "Last 30 days",
                        "year": "Last 365 days", "all": "All time"}.get(period, period)

        lines = [
            f"📊 *Research Engine — Stats ({period_label})*\n",
            f"🔁 Cycles run:         *{s['cycles']}*",
            f"📡 Signals collected:  *{s['signals']}*",
            f"👤 Unique leaders:     *{s['unique_leaders']}*",
            f"🐦 Posts monitored:    *{s['monitor_posts']}*",
            "",
            f"💬 Comments suggested: *{s['comments_suggested']}*",
            f"   ✅ Used:    {s['comments_used']}",
            f"   ⏭  Skipped: {s['comments_skipped']}",
        ]

        if s["top_leaders"]:
            lines.append("\n*Top leaders (by signals):*")
            for i, l in enumerate(s["top_leaders"], 1):
                lines.append(f"  {i}. {l['leader']} — {l['posts']} signals")

        if s["top_pillars"]:
            lines.append("\n*Pillar breakdown:*")
            for p in s["top_pillars"]:
                pillar = p["pillar"].replace("_", " ").title()
                lines.append(f"  • {pillar}: {p['count']}")

        if s["interactions_by_type"]:
            lines.append("\n*Actions taken:*")
            labels = {
                "comment_used":   "Comments posted",
                "post_drafted":   "Posts drafted",
                "brief_drafted":  "Briefs drafted",
                "x_posted":       "X posts published",
            }
            for k, v in s["interactions_by_type"].items():
                lines.append(f"  • {labels.get(k, k)}: {v}")

        return "\n".join(lines)
