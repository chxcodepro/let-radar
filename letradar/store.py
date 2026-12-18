"""本地状态：看过哪些帖子、每帖评论数和最新评论 ID、每条帖子 / 回复的 AI 结论和推送记录。"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from .paths import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
    id INTEGER PRIMARY KEY, title TEXT, author TEXT, category TEXT, kind TEXT,
    comment_count INTEGER, last_comment_id INTEGER, first_seen TEXT, updated TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    key TEXT PRIMARY KEY, thread_id INTEGER, comment_id INTEGER, author TEXT, roles TEXT, source TEXT,
    title TEXT, url TEXT, created_at TEXT, body TEXT,
    status TEXT, note TEXT, tries INTEGER DEFAULT 0, verdict TEXT, pushed INTEGER DEFAULT 0,
    found_at TEXT, analyzed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_posts_found ON posts(found_at);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


STOCK_COLS = [("stock", "TEXT"), ("stock_qty", "INTEGER"), ("stock_note", "TEXT"), ("stock_url", "TEXT"), ("stock_at", "TEXT")]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path=None) -> None:
        self.conn = sqlite3.connect(str(path or (data_dir() / "state.db")), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(posts)")}
            for col, typ in STOCK_COLS:  # 老数据库补上库存几列
                if col not in have:
                    self.conn.execute(f"ALTER TABLE posts ADD COLUMN {col} {typ}")

    def q(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args=()) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args=()) -> None:
        with self.lock:
            self.conn.execute(sql, args)

    # ---------- meta
    def meta(self, k: str, default=None):
        r = self.one("SELECT v FROM meta WHERE k=?", (k,))
        return r["v"] if r else default

    def set_meta(self, k: str, v) -> None:
        self.x("INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))

    # ---------- threads
    def thread(self, tid: int) -> dict | None:
        return self.one("SELECT * FROM threads WHERE id=?", (tid,))

    def add_thread(self, tid: int, *, title: str, author: str | None, category: str | None, kind: str,
                   comment_count: int | None, last_comment_id: int | None) -> None:
        self.x("""INSERT OR IGNORE INTO threads(id, title, author, category, kind, comment_count, last_comment_id, first_seen, updated)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
               (tid, title, author, category, kind, comment_count, last_comment_id, now_iso(), now_iso()))

    def update_thread(self, tid: int, **fields) -> None:
        if not fields:
            return
        fields["updated"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE threads SET {cols} WHERE id=?", (*fields.values(), tid))

    # ---------- posts
    def post(self, key: str) -> dict | None:
        return self.one("SELECT * FROM posts WHERE key=?", (key,))

    def add_post(self, row: dict) -> bool:
        """新记一条帖子 / 回复；已经有了就不动，返回 False。"""
        row = {**row, "found_at": now_iso()}
        cols = list(row)
        with self.lock:
            cur = self.conn.execute(f"INSERT OR IGNORE INTO posts({', '.join(cols)}) VALUES({', '.join('?' for _ in cols)})",
                                    [row[c] for c in cols])
            return cur.rowcount > 0

    def pending(self, limit: int = 20) -> list[dict]:
        return self.q("SELECT * FROM posts WHERE status='pending' ORDER BY created_at LIMIT ?", (limit,))

    def expire_pending(self, max_age: float) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age)
        self.x("""UPDATE posts SET status='stale', note=?, analyzed_at=? WHERE status='pending'
                  AND COALESCE(julianday(created_at), julianday(found_at)) < julianday(?)""",
               (f"发布超过 {max_age:g} 小时，不推送", now_iso(), cutoff.isoformat()))

    def set_result(self, key: str, *, status: str, note: str = "", verdict: dict | None = None, pushed: bool = False) -> None:
        self.x("UPDATE posts SET status=?, note=?, verdict=?, pushed=?, analyzed_at=? WHERE key=?",
               (status, note, json.dumps(verdict, ensure_ascii=False) if verdict is not None else None,
                1 if pushed else 0, now_iso(), key))

    def set_stock(self, key: str, verdict: str, *, qty: int | None, note: str, url: str) -> None:
        self.x("UPDATE posts SET stock=?, stock_qty=?, stock_note=?, stock_url=?, stock_at=? WHERE key=?",
               (verdict, qty, note, url, now_iso(), key))

    def set_pushed(self, key: str, note: str) -> None:
        self.x("UPDATE posts SET pushed=1, note=? WHERE key=?", (note, key))

    def bump_tries(self, key: str, note: str) -> int:
        self.x("UPDATE posts SET tries=tries+1, note=? WHERE key=?", (note, key))
        return (self.post(key) or {}).get("tries", 0)

    def requeue(self, key: str) -> None:
        self.x("UPDATE posts SET status='pending', tries=0, note='' WHERE key=?", (key,))

    def recent(self, *, pushed_only: bool, limit: int = 300) -> list[dict]:
        where = "WHERE pushed=1" if pushed_only else ""
        return self.q(f"SELECT * FROM posts {where} ORDER BY found_at DESC, created_at DESC LIMIT ?", (limit,))

    def counts_since(self, since_iso: str) -> dict:
        r = self.one("SELECT COUNT(*) AS seen, SUM(status IN ('deal','not')) AS analyzed, SUM(pushed) AS pushed "
                     "FROM posts WHERE found_at >= ?", (since_iso,)) or {}
        return {k: int(r.get(k) or 0) for k in ("seen", "analyzed", "pushed")}
