"""窗口（pywebview 网页）调用的 Python 接口：window.pywebview.api.xxx()。

每个方法都在 pywebview 的工作线程里跑，可以阻塞（比如测试 AI）；返回值是能转成 JSON 的 dict / list。
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone

from . import __version__, ai, autostart, stock
from .ai import AIError, Analyzer
from .config import TYPES
from .paths import data_dir
from .watcher import _parse_time, verdict_of

log = logging.getLogger(__name__)

VIEWS = {
    "pushed": "pushed=1",
    "all": "1=1",
    "deals": "status='deal'",
    "filtered": "(status IN ('not','skipped','stale','error') OR (status='deal' AND pushed=0))",
    "excluded": "(status IN ('not','skipped','stale','error') OR (status='deal' AND pushed=0))",
    "pending": "status='pending'",
}
STATUS_TEXT = {"pending": "等待分析", "deal": "是优惠", "not": "不是优惠", "skipped": "没有价格", "stale": "太旧，没推送", "error": "分析出错"}


def _why(p: dict) -> str:
    """没推送的原因分类：not 不是优惠 / skipped 没价格 / stale 太旧 / error 出错 / type 类型没勾选。"""
    if p["status"] == "deal":
        if p["pushed"]:
            return ""
        return "soldout" if p.get("stock") == "out" else "type"
    return p["status"] if p["status"] in ("not", "skipped", "stale", "error") else ""


def _snippet(body: str | None, n: int = 160) -> str:
    """回复正文的第一段有字的内容（去掉 Markdown 记号、引用和链接），列表里代替帖子标题显示。"""
    for line in (body or "").splitlines():
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)  # 图片
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)  # 链接只留文字
        line = re.sub(r"^[>#*\-\s]+|[*_`]+", "", line).strip()
        if len(line) >= 4 and not line.lower().startswith(("quote", "said:")):
            return line[:n]
    return ""


def _iso_local(iso: str | None) -> str | None:
    t = _parse_time(iso)
    return t.astimezone().isoformat() if t else None


class Api:
    def __init__(self, app) -> None:
        self._app = app

    # ---------- 状态
    def state(self) -> dict:
        a = self._app
        st = dict(a.watcher.status)
        now = datetime.now(timezone.utc)
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        today = a.store.counts_since(midnight.replace(microsecond=0).isoformat())
        day = a.store.counts_since((now - timedelta(hours=24)).replace(microsecond=0).isoformat())
        pending = a.store.one("SELECT COUNT(*) AS n FROM posts WHERE status='pending'")["n"]
        since24 = (now - timedelta(hours=24)).replace(microsecond=0).isoformat()
        filtered = a.store.one(f"SELECT COUNT(*) AS n FROM posts WHERE {VIEWS['filtered']} AND found_at >= ?", (since24,))["n"]
        return {
            "version": a.version,
            "app_version": __version__,
            "paused": a.watcher.paused,
            "state": st.get("state"),
            "error": st.get("error") or "",
            "warn": st.get("warn") or "",
            "quota_retry_at": st.get("quota_retry_at") or 0,
            "last_check": st.get("last_check"),
            "next_check": st.get("next_check"),
            "now": time.time(),
            "ai_ready": a.cfg.ai_ready(),
            "ai_model": a.cfg.get("ai_model"),
            "baseline_done": bool(a.store.meta("baseline_done")),
            "threads": a.store.one("SELECT COUNT(*) AS n FROM threads")["n"],
            "mega": [r["title"] for r in a.store.q("SELECT title FROM threads WHERE kind='mega' ORDER BY id DESC LIMIT 3")],
            "today": today,
            "day": day,
            "pending": pending,
            "filtered_24h": filtered,
            "interval_sec": int(a.cfg.get("interval_sec") or 90),
        }

    # ---------- 记录
    def posts(self, view: str = "pushed", q: str = "", limit: int = 300) -> list[dict]:
        where = [VIEWS.get(view, VIEWS["pushed"])]
        args: list = []
        q = (q or "").strip()
        if q:
            where.append("(title LIKE ? OR author LIKE ? OR verdict LIKE ? OR body LIKE ?)")
            args += [f"%{q}%"] * 4
        rows = self._app.store.q(f"SELECT * FROM posts WHERE {' AND '.join(where)} ORDER BY found_at DESC, created_at DESC LIMIT ?",
                                 (*args, max(1, min(int(limit), 1000))))
        return [self._row(p) for p in rows]

    def post(self, key: str) -> dict | None:
        p = self._app.store.post(key)
        if not p:
            return None
        row = self._row(p)
        row["body"] = (p.get("body") or "")[:6000]
        row["timeline"] = self._timeline(p)
        return row

    def _row(self, p: dict) -> dict:
        v = verdict_of(p)
        return {
            "key": p["key"], "source": p["source"], "author": p["author"], "title": p["title"], "url": p["url"],
            "created_at": _iso_local(p["created_at"]), "found_at": _iso_local(p["found_at"]),
            "analyzed_at": _iso_local(p["analyzed_at"]), "status": p["status"], "status_text": STATUS_TEXT.get(p["status"], p["status"]),
            "pushed": bool(p["pushed"]), "note": p.get("note") or "", "tries": p.get("tries") or 0,
            "provider": v.get("provider") or "", "headline": v.get("headline") or "", "price": v.get("price") or "", "coupon": v.get("coupon") or "",
            "types": v.get("types") or [], "summary": v.get("summary") or "", "reason": v.get("reason") or "",
            "is_deal": bool(v.get("is_deal")),
            "price_year": v.get("price_year_usd") or ai.price_per_year(v.get("price") or ""),
            "snippet": _snippet(p.get("body")), "why": _why(p),
            "stock": p.get("stock") or "", "stock_qty": p.get("stock_qty"), "stock_note": p.get("stock_note") or "",
            "stock_url": p.get("stock_url") or "", "stock_at": _iso_local(p.get("stock_at")),
            "stock_checking": p["key"] in getattr(getattr(self._app, "stock", None), "slow_pending", ()),
        }

    def _timeline(self, p: dict) -> list[dict]:
        """这条帖子走过的每一站（新的在前）：抓到 → 筛选 → AI → 推送。"""
        v = verdict_of(p)
        st = p["status"]
        steps = [{"at": _iso_local(p["found_at"]), "stage": "found", "state": "done",
                  "text": f"抓到{p['source'] or ''}", "detail": f"作者 {p['author'] or '?'} · 发布于 {_iso_local(p['created_at']) or '未知时间'}"}]
        if st == "stale":
            steps.append({"at": _iso_local(p["analyzed_at"] or p["found_at"]), "stage": "filter", "state": "stop", "text": "太旧，没交给 AI",
                          "detail": p.get("note") or ""})
        elif st == "skipped":
            steps.append({"at": _iso_local(p["found_at"]), "stage": "filter", "state": "stop", "text": "没有价格，没交给 AI",
                          "detail": "回复里看不到价格、折扣或优惠码"})
        else:
            steps.append({"at": _iso_local(p["found_at"]), "stage": "filter", "state": "done", "text": "交给 AI 判断", "detail": ""})
            if st == "pending":
                steps.append({"at": None, "stage": "ai", "state": "wait",
                              "text": "等待 AI" + (f"（已重试 {p['tries']} 次）" if p.get("tries") else ""), "detail": p.get("note") or ""})
            elif st == "error":
                steps.append({"at": _iso_local(p["analyzed_at"]), "stage": "ai", "state": "error", "text": "AI 分析出错", "detail": p.get("note") or ""})
            else:
                verdict = "是优惠" if v.get("is_deal") else "不是优惠"
                if v.get("types"):
                    verdict += f"（{'、'.join(v['types'])}）"
                steps.append({"at": _iso_local(p["analyzed_at"]), "stage": "ai", "state": "done" if v.get("is_deal") else "stop",
                              "text": f"AI：{verdict}", "detail": v.get("reason") or ""})
                if p["pushed"]:
                    steps.append({"at": _iso_local(p["analyzed_at"]), "stage": "push", "state": "done", "text": "已弹出 Windows 通知", "detail": ""})
                elif v.get("is_deal"):
                    steps.append({"at": _iso_local(p["analyzed_at"]), "stage": "push", "state": "stop", "text": "没推送", "detail": p.get("note") or ""})
        return list(reversed(steps))

    def reanalyze(self, key: str) -> bool:
        st = self._app.store
        st.requeue(key)
        st.x("UPDATE posts SET created_at=? WHERE key=?", (datetime.now(timezone.utc).replace(microsecond=0).isoformat(), key))
        self._app.bump()
        self._app.watcher.check_now()
        return True

    # ---------- 设置
    def settings(self) -> dict:
        c = self._app.cfg
        return {"ai_base_url": c.get("ai_base_url"), "ai_api_key": c.get("ai_api_key"), "ai_model": c.get("ai_model"),
                "push_types": c.get("push_types"), "types": TYPES, "watch_replies": bool(c.get("watch_replies")),
                "watch_megathread": bool(c.get("watch_megathread")), "interval_sec": c.get("interval_sec"),
                "max_age_hours": c.get("max_age_hours"), "autostart": autostart.is_enabled(),
                "start_minimized": bool(c.get("start_minimized")), "data_dir": str(data_dir()),
                "stock_check": bool(c.get("stock_check")), "stock_recheck": bool(c.get("stock_recheck")),
                "cf_bypass_url": c.get("cf_bypass_url") or "", "cf_bypass_token": c.get("cf_bypass_token") or "",
                "cf_bypass_builtin": bool(c.get("cf_bypass_builtin", True)), "cf_bypass_state": getattr(self._app.bypass, "state", "")}

    def save_settings(self, values: dict) -> dict:
        try:
            v = {
                "ai_base_url": str(values.get("ai_base_url") or "").strip(),
                "ai_api_key": str(values.get("ai_api_key") or "").strip(),
                "ai_model": str(values.get("ai_model") or "").strip(),
                "push_types": [t for t in values.get("push_types") or [] if t in TYPES],
                "watch_replies": bool(values.get("watch_replies")),
                "watch_megathread": bool(values.get("watch_megathread")),
                "interval_sec": max(30, int(values.get("interval_sec") or 90)),
                "max_age_hours": max(1.0, float(values.get("max_age_hours") or 24)),
                "start_minimized": bool(values.get("start_minimized")),
                "stock_check": bool(values.get("stock_check")),
                "stock_recheck": bool(values.get("stock_recheck")),
                "cf_bypass_url": str(values.get("cf_bypass_url") or "").strip(),
                "cf_bypass_token": str(values.get("cf_bypass_token") or "").strip(),
                "cf_bypass_builtin": bool(values.get("cf_bypass_builtin")),
            }
        except (TypeError, ValueError):
            return {"ok": False, "error": "检查间隔和小时数要填数字"}
        if not v["push_types"]:
            return {"ok": False, "error": "一个类型都没勾，就不会推送任何东西。至少勾一个。"}
        c = self._app.cfg
        bypass_changed = any(c.get(k) != v[k] for k in ("cf_bypass_builtin", "cf_bypass_url"))
        c.update(v)
        if bypass_changed:  # 内置开关 / 外部地址改了：按新设置开或关内置过盾服务
            threading.Thread(target=self._app.start_bypass, daemon=True).start()
        try:
            autostart.set_enabled(bool(values.get("autostart")))
        except OSError as e:
            return {"ok": False, "error": f"设置已保存，但开机自启没设上：{e}"}
        log.info("设置已保存")
        self._app.watcher.check_now()
        return {"ok": True, "settings": self.settings()}

    def _ai_values(self, values: dict | None) -> dict:
        """设置页上正在填的值（还没保存）；没传就用已保存的。"""
        c = self._app.cfg
        return {k: str((values or {}).get(k, c.get(k)) or "").strip() for k in ("ai_base_url", "ai_api_key", "ai_model")}

    def ai_url(self, base: str) -> dict:
        b = ai.api_base(base)
        return {"base": b, "chat": b + "/chat/completions" if b else ""}

    def list_models(self, values: dict | None = None) -> dict:
        v = self._ai_values(values)
        if not v["ai_base_url"]:
            return {"ok": False, "error": "先填接口地址"}
        try:
            return {"ok": True, "models": ai.list_models(v["ai_base_url"], v["ai_api_key"])}
        except AIError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def test_model(self, values: dict | None = None) -> dict:
        v = self._ai_values(values)
        if not all(v.values()):
            return {"ok": False, "error": "先把接口地址、API Key、模型都填上"}
        try:
            return {"ok": True, **ai.ping(v["ai_base_url"], v["ai_api_key"], v["ai_model"])}
        except AIError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def test_ai(self, values: dict | None = None) -> dict:
        v = self._ai_values(values)
        if not all(v.values()):
            return {"ok": False, "error": "先把接口地址、API Key、模型都填上"}
        try:
            sample = self._app.watcher.sample_post()
            if not sample:
                return {"ok": False, "error": "没拿到 Offers 版块的帖子，稍后再试"}
            v = Analyzer(v).analyze(title=sample["title"], body=sample["body"], author=sample["author"], source=sample["source"])
            return {"ok": True, "sample": {"title": sample["title"], "url": sample["url"]}, "verdict": v}
        except AIError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def test_notify(self) -> dict:
        ok = self._app.notifier.show("测试通知 · LET 优惠雷达", ["有 VPS 优惠时就会这样弹出来", "点这条通知会打开 LET 优惠雷达"],
                                     attribution="测试")
        return {"ok": ok, "error": "" if ok else "通知没发出去：看看日志，也检查一下 Windows 的「通知」设置和专注助手"}

    # ---------- 库存
    def recheck_stock(self, key: str) -> dict:
        """手动重查一条优惠的库存：先直接看；被 Cloudflare 拦住、又配了过盾服务，就交给后台慢慢看。"""
        a = self._app
        p = a.store.post(key)
        if not p:
            return {"ok": False, "error": "找不到这条记录"}
        v = verdict_of(p)
        links = stock.order_links(p.get("body") or "", v.get("order_url") or "")
        if not links:
            a.store.set_stock(key, "unknown", qty=None, note="帖子里没找到下单链接", url="")
            a.bump()
            return {"ok": True, "text": "帖子里没找到下单链接"}
        ev = a.stock.check(links, v.get("plan") or "", use_bypass=False)
        if a.stock.needs_bypass(ev) and a.stock.submit_slow(key, links, v.get("plan") or ""):
            a.bump()
            return {"ok": True, "text": "下单页被 Cloudflare 拦住了，已交给过盾服务在后台核实，稍后自动更新"}
        a.watcher.apply_stock(key, ev)
        return {"ok": True, "text": f"{stock.VERDICT_TEXT.get(ev['verdict'], '')}：{ev.get('reason') or ''}"}

    def test_bypass(self, values: dict | None = None) -> dict:
        v = values or {}
        return self._app.stock.test_bypass(str(v.get("cf_bypass_url") or ""), str(v.get("cf_bypass_token") or ""))

    # ---------- 操作
    def set_interval(self, sec) -> dict:
        try:
            sec = max(30, min(3600, int(sec)))
        except (TypeError, ValueError):
            return {"ok": False, "error": "间隔要是数字"}
        self._app.watcher.set_interval(sec)
        log.info("检查间隔改成 %d 秒", sec)
        return {"ok": True, "interval_sec": sec}

    def check_now(self) -> bool:
        self._app.watcher.check_now()
        return True

    def toggle_pause(self) -> bool:
        w = self._app.watcher
        w.paused = not w.paused
        if not w.paused:
            w.check_now()
        log.info("监控已%s", "暂停" if w.paused else "继续")
        self._app.refresh_tray()
        return w.paused

    def open_url(self, url: str) -> bool:
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            webbrowser.open(url)
            return True
        return False

    def open_data_dir(self) -> bool:
        os.startfile(data_dir())
        return True

    def logs(self) -> list[str]:
        return list(self._app.log_lines)[-300:]

    def hide(self) -> bool:
        self._app.hide_window()
        return True
