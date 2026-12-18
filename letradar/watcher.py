"""后台监控：每隔一会儿看一遍 LowEndTalk，有新帖 / 商家新回复就交给 AI，是 VPS 优惠就弹通知。

怎么保证不漏：
- 新帖：Offers 版块 RSS（最近活跃的 100 帖，带一楼全文）+ Offers 列表页；帖子 ID 比上次见过的最大 ID 大就是新帖。
- 回复：Offers 列表页、全站列表页给出每帖的评论数；评论数涨了就从帖子最后一页往前翻，翻到上次记下的最新评论为止
  （最多翻 MAX_TAIL_PAGES 页）。只看楼主自己的回复（加方案、补货），Megathread 里只看商家和管理员。
  以前用的 /discussion/getnew/{帖子}/{评论 ID} 接口，2026年12月起论坛对所有帖子都回 404，不再用。
- 单个帖子出错（被删、页面打不开）只跳过这个帖子，不耽误同一轮里别的帖子。
- 第一次运行只记下现有帖子和评论数，不推送；电脑关机后再开，会补看关机期间的新帖和回复，
  但超过「只推送 N 小时内」的不再推送。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

from . import lethtml
from .ai import AIError, AIQuotaError, Analyzer, is_quota_error, should_push
from .config import Config
from .fetch import Blocked, LetClient, NeedLogin, NotFound, Unreachable
from .paths import LET_BASE
from .stock import VERDICT_TEXT, order_links, qty_of
from .store import Store, now_iso

log = logging.getLogger(__name__)

STAFF_ROLES = {"administrator", "moderator", "supermoderator", "megathreadsquad"}
# 回复里得有价格的样子才交给 AI（省钱；楼主的「谢谢」「已发货」不用问 AI）
PRICE_RE = re.compile(
    r"[$€£¥]\s?\d|\d\s?(?:usd|eur|gbp|cny|rmb)\b|/\s?(?:mo|month|yr|year|annually)\b|\bper\s+(?:month|year)\b|"
    r"\d+\s?%\s?off\b|\bcoupon\b|\bpromo\s*code\b", re.I)
MAX_TAIL_PAGES = 3
MAX_MISSING_PAGES = 2  # 评论被删过时，按评论数算出的最后几页可能不存在（404），最多往前退这么多页
MAX_BUMPED_PER_CHECK = 40  # 长时间关机后再开，一次最多补看这么多个被顶上来的老帖
CLOCK_SLACK = timedelta(minutes=2)  # 论坛和本机的时钟差
QUOTA_RETRY_SEC = 5 * 60


def _parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class Watcher(threading.Thread):
    def __init__(self, cfg: Config, store: Store, client: LetClient, analyzer: Analyzer, notifier, emit=None, stock=None) -> None:
        super().__init__(daemon=True, name="watcher")
        self.cfg, self.store, self.client, self.analyzer, self.notifier = cfg, store, client, analyzer, notifier
        self.stock = stock  # StockChecker；没给就不查库存（测试里也用假的）
        self.emit = emit or (lambda *a, **k: None)
        self.wake = threading.Event()
        self.retry_ai = threading.Event()
        self._probe_index = 0
        self.stopping = threading.Event()
        self.paused = False
        self.status = {"state": "starting", "error": "", "warn": "", "last_check": None, "next_check": None,
                       "quota_retry_at": float(store.meta("quota_retry_at") or 0)}
        self._restore_quota_errors()

    # ================================================================ 循环
    def run(self) -> None:
        while not self.stopping.is_set():
            if not self.paused:
                self.check_once()
            interval = max(30, int(self.cfg.get("interval_sec") or 90))
            self.status["next_check"] = time.time() + interval
            self.emit("status")
            while not self.stopping.is_set() and not self.wake.is_set():
                left = self.status["next_check"] - time.time()
                if left <= 0:
                    break
                self.wake.wait(min(left, 1.0))
            self.wake.clear()

    def check_now(self) -> None:
        self.retry_ai.set()  # 手动检查、保存设置时不用等额度重试间隔
        self.wake.set()

    def set_interval(self, sec: int) -> None:
        """改检查间隔：存进设置，这一轮的下次检查时间也按新间隔算（从上次检查开始数）。"""
        self.cfg.update({"interval_sec": sec})
        base = self.status.get("last_check") or time.time()
        self.status["next_check"] = max(time.time(), base + sec)
        self.emit("status")

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()

    def check_once(self) -> None:
        self.status["state"] = "checking"
        self.emit("status")
        try:
            self.discover()
            self.status["error"] = ""
        except Blocked as e:
            self.status["error"] = f"LowEndTalk 暂时拒绝访问（{e}），稍后自动重试"
            log.warning(self.status["error"])
        except Unreachable as e:  # 论坛那边的临时故障：一行警告，不打整段堆栈
            self.status["error"] = f"LowEndTalk 暂时连不上（{e}），下一轮自动重试"
            log.warning(self.status["error"])
        except Exception as e:
            self.status["error"] = f"检查帖子出错：{type(e).__name__}: {e}"
            log.exception("检查帖子出错")
        try:
            self.analyze_pending()
        except Exception as e:
            self.status["error"] = f"AI 分析出错：{type(e).__name__}: {e}"
            log.exception("AI 分析出错")
        try:
            self.recheck_stock()
        except Exception:
            log.exception("复查库存出错")
        self.status["state"] = "error" if self.status["error"] else "ok"
        self.status["last_check"] = time.time()
        self.emit("status")

    # ================================================================ 找新帖、新回复
    def discover(self) -> None:
        # 没记过「见过的最大帖子 ID」也当第一次：不然列表里 100 个帖子全会被当成新帖
        first = not self.store.meta("baseline_done") or self.store.meta("max_offer_id") is None
        max_id = int(self.store.meta("max_offer_id") or 0)
        started = datetime.now(timezone.utc)
        prev = _parse_time(self.store.meta("listing_at")) or _parse_time(self.store.meta("baseline_done"))
        oldest = started - timedelta(hours=float(self.cfg.get("max_age_hours") or 24))
        cutoff = max(prev - CLOCK_SLACK, oldest) if prev else oldest  # 这之后发的回复算新回复
        bumped = 0

        rss: dict[int, dict] = {}
        try:
            rss = {it["id"]: it for it in lethtml.parse_rss(self.client.get("/categories/offers/feed.rss"))}
        except Blocked:
            raise
        except Exception as e:
            log.warning("Offers RSS 读取失败（靠列表页兜底）：%s", str(e)[:160])

        listed: dict[int, dict] = {}
        for it in lethtml.parse_listing(self.client.get("/categories/offers")):
            listed[it["id"]] = {**it, "kind": "offer", "category": it.get("category") or "Offers"}
        if self.cfg.get("watch_megathread") or not listed:
            mega = re.compile(self.cfg.get("mega_pattern") or r"mega\s*-?\s*thread", re.I)
            for it in lethtml.parse_listing(self.client.get("/discussions")):
                if it["id"] in listed or (it.get("announcement") and not mega.search(it["title"])):
                    continue
                if (it.get("category") or "").lower() == "offers":
                    listed[it["id"]] = {**it, "kind": "offer"}
                elif mega.search(it["title"]):
                    listed[it["id"]] = {**it, "kind": "mega"}
        for did, it in rss.items():  # RSS 里有、列表里没有（列表请求失败等）
            listed.setdefault(did, {**it, "kind": "offer", "comment_count": None})

        offer_ids = [did for did, it in listed.items() if it["kind"] == "offer"]
        for did in sorted(listed):
            it = listed[did]
            t = self.store.thread(did)
            if t is None:
                is_new = not first and it["kind"] == "offer" and did > max_id
                self.store.add_thread(did, title=it["title"], author=it.get("author"), category=it.get("category"),
                                      kind=it["kind"], comment_count=0 if is_new else it.get("comment_count"),
                                      last_comment_id=0 if is_new else None)
                if is_new:
                    fresh = self._guarded(did, self._new_thread, did, it, rss.get(did))
                    if fresh is None:
                        continue
                    if it.get("comment_count"):
                        if fresh:
                            self._guarded(did, self._new_comments, self.store.thread(did), it["comment_count"])
                        else:  # 一楼都已经太旧（长时间关机后再开）：不去拉它的评论，之后有新回复再看
                            self.store.update_thread(did, comment_count=it["comment_count"], last_comment_id=None)
                elif not first and it.get("comment_count") and self._active_since(it, cutoff):
                    # 没见过的老帖出现在列表里：多半是有人回复把它顶了上来，这条回复不能漏
                    t = self.store.thread(did)
                    if self._watching(t):
                        if bumped < MAX_BUMPED_PER_CHECK:
                            bumped += 1
                            self._guarded(did, self._bumped, t, it["comment_count"], cutoff)
                        else:
                            log.warning("被顶上来的老帖太多，帖子 %s 这次没补看", did)
                continue
            if it.get("title") and it["title"] != t["title"]:
                self.store.update_thread(did, title=it["title"])
            cnt = it.get("comment_count")
            if cnt is None:
                continue
            if t["comment_count"] is None or first:
                self.store.update_thread(did, comment_count=cnt)
            elif cnt > t["comment_count"] and self._watching(t):
                self._guarded(did, self._new_comments, t, cnt)
            elif cnt != t["comment_count"]:
                self.store.update_thread(did, comment_count=cnt)  # 评论被删了，或这类帖子没在看

        if offer_ids or first:
            self.store.set_meta("max_offer_id", max([max_id, *offer_ids]))
        self.store.set_meta("listing_at", started.isoformat(timespec="seconds"))
        if first:
            self.store.set_meta("baseline_done", now_iso())
            log.info("第一次运行：记下了 %d 个帖子，之后有新帖、新回复才推送", len(listed))
            self.emit("baseline", len(listed))

    def _guarded(self, did: int, fn, *args):
        """看单个帖子：出错只跳过这个帖子（下一轮再试），不耽误同一轮里别的帖子。
        被 Cloudflare 拦、论坛连不上这种整站的问题照样往外抛，整轮停下。"""
        try:
            return fn(*args)
        except (Blocked, Unreachable):
            raise
        except Exception as e:
            log.warning("帖子 %s 这次没看成，下一轮再试：%s: %s", did, type(e).__name__, str(e)[:160])
            return None

    def _watching(self, t: dict) -> bool:
        return bool(self.cfg.get("watch_megathread" if t["kind"] == "mega" else "watch_replies"))

    def _new_thread(self, did: int, it: dict, rss_item: dict | None) -> bool:
        """记下新帖一楼，返回它是不是在「只推送 N 小时内」以内。"""
        if rss_item:
            op = {"author": rss_item.get("author") or it.get("author"), "roles": [], "created_at": rss_item.get("created_at"),
                  "extract_md": rss_item.get("extract_md") or rss_item.get("body_md")}
        else:
            op = lethtml.parse_discussion_page(self.client.get(f"/discussion/{did}/x/p1")).get("op")
        if not op:
            log.warning("新帖 %s 拿不到一楼内容", did)
            return True
        url = it.get("url") or f"{LET_BASE}/discussion/{did}"
        log.info("新帖 %s：%s", did, it["title"])
        self._add(key=f"d{did}", thread_id=did, comment_id=None, author=op.get("author"), roles=op.get("roles") or [],
                  source="新帖", title=it["title"], url=urljoin(LET_BASE, url), created_at=op.get("created_at"),
                  body=op.get("extract_md") or "", need_price=False)
        return not self._too_old(op.get("created_at"))

    def _too_old(self, created_at: str | None, found_at: str | None = None) -> bool:
        t = _parse_time(created_at) or _parse_time(found_at)
        return bool(t and t < datetime.now(timezone.utc) - timedelta(hours=float(self.cfg.get("max_age_hours") or 24)))

    def _new_comments(self, t: dict, cnt: int) -> None:
        did, since = t["id"], t["last_comment_id"]
        try:
            if since is not None:
                comments = self._since(did, cnt, since)
                fresh = [c for c in comments if c["comment_id"] > since]
            else:
                prev = t["comment_count"] if t["comment_count"] is not None else cnt
                delta = max(0, cnt - prev)
                comments = self._tail(did, cnt, delta)
                fresh = comments[-delta:] if delta else []
        except NeedLogin:
            log.warning("帖子 %s 要登录才能看，跳过", did)
            self.store.update_thread(did, comment_count=cnt)
            return
        except NotFound:
            log.warning("帖子 %s 打不开（404，可能被删了或移走了），跳过这次的新回复", did)
            self.store.update_thread(did, comment_count=cnt)
            return
        last = max([since or 0, *(c["comment_id"] for c in comments)])
        self.store.update_thread(did, comment_count=cnt, last_comment_id=last or since)
        self._consider(t, fresh)

    @staticmethod
    def _active_since(it: dict, cutoff: datetime) -> bool:
        """列表上这个帖子最后一条回复的时间在 cutoff 之后（列表没给时间就当是）。"""
        t = _parse_time(it.get("last_comment_at"))
        return t is None or t > cutoff

    def _bumped(self, t: dict, cnt: int, cutoff: datetime) -> None:
        """第一次见到、又不是新发的帖子：从最后一页往前翻到 cutoff 之前，把 cutoff 之后发的回复照常判断。"""
        did = t["id"]
        got: dict[int, dict] = {}
        try:
            for page_no, comments in self._pages_back(did, cnt):
                for c in comments:
                    got[c["comment_id"]] = c
                times = [_parse_time(c.get("created_at")) for c in comments]
                if not comments or any(x is not None and x <= cutoff for x in times):
                    break
        except NeedLogin:
            log.warning("帖子 %s 要登录才能看，跳过", did)
            return
        except NotFound:
            log.warning("帖子 %s 打不开（404，可能被删了或移走了），跳过", did)
            return
        comments = [got[k] for k in sorted(got)]
        if comments:
            self.store.update_thread(did, comment_count=cnt, last_comment_id=comments[-1]["comment_id"])
        fresh = [c for c in comments if (x := _parse_time(c.get("created_at"))) is not None and x > cutoff]
        log.info("老帖 %s 被新回复顶了上来，上次检查后有 %d 条新回复", did, len(fresh))
        self._consider(t, fresh)

    def _consider(self, t: dict, comments: list[dict]) -> None:
        """新回复逐条看：是楼主 / 商家 / 管理员发的才进待分析队列。"""
        for c in comments:
            source = self._candidate(t, c)
            if not source:
                continue
            self._add(key=f"c{c['comment_id']}", thread_id=t["id"], comment_id=c["comment_id"], author=c["author"],
                      roles=c.get("roles") or [], source=source, title=t["title"],
                      url=f"{LET_BASE}/discussion/comment/{c['comment_id']}/#Comment_{c['comment_id']}",
                      created_at=c.get("created_at"), body=c.get("extract_md") or c.get("body_md") or "", need_price=True)

    def _tail(self, did: int, cnt: int, delta: int) -> list[dict]:
        """没记过最新评论 ID 的帖子：从最后一页往前翻，拿到最新的 delta 条（至少拿一页，用来记下最新评论 ID）。"""
        got: dict[int, dict] = {}
        for page_no, comments in self._pages_back(did, cnt):
            for c in comments:
                got[c["comment_id"]] = c
            if len(got) >= delta:
                break
        return [got[k] for k in sorted(got)]

    def _since(self, did: int, cnt: int, since: int) -> list[dict]:
        """记过最新评论 ID 的帖子：从最后一页往前翻，翻到 ID 不大于 since 的评论为止，返回翻到的全部评论（按 ID 排好）。"""
        got: dict[int, dict] = {}
        reached = False
        for page_no, comments in self._pages_back(did, cnt):
            for c in comments:
                got[c["comment_id"]] = c
            if page_no == 1 or not comments or min(c["comment_id"] for c in comments) <= since:
                reached = True
                break
        if not reached:
            log.info("帖子 %s 上次检查后的新回复超过 %d 页，只看了最新的 %d 页", did, MAX_TAIL_PAGES, MAX_TAIL_PAGES)
        return [got[k] for k in sorted(got)]

    def _pages_back(self, did: int, cnt: int):
        """从最后一页往前，一页页给出（页码, 评论列表）（最多 MAX_TAIL_PAGES 页）。
        评论被删过的话，按评论数算出的最后一页可能不存在（404），就往前退一页再试；第一页也 404 说明帖子没了，抛 NotFound。"""
        last = lethtml.last_page_for(cnt)
        pages = missing = 0
        for p in range(last, 0, -1):
            try:
                html = self.client.get(f"/discussion/{did}/x/p{p}")
            except NotFound:
                missing += 1
                if p == 1 or missing > MAX_MISSING_PAGES:
                    raise
                continue
            yield p, lethtml.parse_discussion_page(html)["comments"]
            pages += 1
            if pages >= MAX_TAIL_PAGES:
                return

    def _candidate(self, t: dict, c: dict) -> str | None:
        """这条回复要不要看：Offers 帖只看楼主自己的；Megathread 只看商家和管理员的。"""
        roles = {r.lower() for r in c.get("roles") or []}
        if t["kind"] == "offer":
            return "楼主回复" if t.get("author") and c["author"] == t["author"] else None
        if t["kind"] == "mega" and (c.get("is_provider") or roles & STAFF_ROLES):
            return "Megathread"
        return None

    def _add(self, *, key: str, need_price: bool, roles: list[str], body: str, created_at: str | None, **row) -> None:
        status, note = "pending", ""
        created = _parse_time(created_at)
        max_age = float(self.cfg.get("max_age_hours") or 24)
        if created and created < datetime.now(timezone.utc) - timedelta(hours=max_age):
            status, note = "stale", f"发布超过 {max_age:g} 小时，不推送"
        elif need_price and not PRICE_RE.search(body):
            status, note = "skipped", "没有价格信息，没交给 AI"
        added = self.store.add_post({**row, "key": key, "roles": ",".join(roles), "body": body,
                                     "created_at": created.isoformat() if created else created_at, "status": status, "note": note})
        if added:
            self.emit("found", key)

    # ================================================================ AI 判断 + 推送
    def _restore_quota_errors(self) -> None:
        """旧版本把额度不足当成单帖失败。只恢复时效内、未推送的记录，保留原发布时间。"""
        rows = self.store.q("SELECT key, created_at, found_at, note FROM posts "
                            "WHERE status IN ('error','pending') AND pushed=0 AND note LIKE 'AI 接口%HTTP %'")
        restored = 0
        for p in rows:
            match = re.search(r"HTTP (\d{3})\b", p["note"])
            if match and is_quota_error(int(match[1]), p["note"]) and not self._too_old(p["created_at"], p["found_at"]):
                self.store.requeue(p["key"])
                restored += 1
        if restored:
            log.info("已将 %d 条因 AI 额度不足而失败的记录放回待分析队列", restored)

    def _defer_analysis(self) -> None:
        retry_at = time.time() + QUOTA_RETRY_SEC
        self.store.set_meta("quota_retry_at", retry_at)
        self.status["quota_retry_at"] = retry_at

    def _wait_for_quota(self) -> None:
        self._defer_analysis()
        self.status["warn"] = ""
        log.warning("AI 额度不足，继续抓帖，%d 分钟后再尝试分析", QUOTA_RETRY_SEC // 60)
        if not self.store.meta("quota_notified"):
            sent = self.notifier.show("AI 额度不足，优惠分析暂停", [
                "仍在监控论坛，额度恢复后会自动补分析时限内的帖子。",
                "请补充额度或更换 AI 接口，然后点「立即检查」。"])
            if sent:
                self.store.set_meta("quota_notified", 1)

    def analyze_pending(self) -> None:
        force = self.retry_ai.is_set()
        self.retry_ai.clear()
        max_age = float(self.cfg.get("max_age_hours") or 24)
        if self.status["quota_retry_at"]:
            # 等待期间也要清理过期项，避免显示虚高的积压数量。
            self.store.expire_pending(max_age)
            if not force and time.time() < self.status["quota_retry_at"]:
                return
        self.status["warn"] = ""
        pending = self.store.pending(30)
        if not pending:
            return
        if not self.analyzer.configured():
            self.status["warn"] = "还没填 AI 设置：新帖先攒着，填好后自动分析"
            return
        if self._probe_index:
            # 有些帖子始终无法让 AI 返回有效结果，换一条确认恢复，避免卡住整批。
            i = self._probe_index % len(pending)
            pending = pending[i:] + pending[:i]
        for p in pending:
            if self.stopping.is_set():
                return
            if self._too_old(p["created_at"], p["found_at"]):
                self.store.set_result(p["key"], status="stale", note=f"发布超过 {max_age:g} 小时，不推送")
                continue
            try:
                v = self.analyzer.analyze(title=p["title"] or "", body=p["body"] or "", author=p["author"] or "", source=p["source"] or "")
            except AIQuotaError:
                self._wait_for_quota()
                return  # 所有帖子共用一个接口，留在队列里，下一次只用首条试探
            except AIError as e:
                if self.status["quota_retry_at"]:
                    # 探测时网络或配置也可能出错。不能因此把整个积压队列重试到放弃。
                    self._defer_analysis()
                    self._probe_index += 1
                    self.status["warn"] = "重试失败，请检查 AI 接口设置。" if e.fatal else "重试失败，稍后再试。"
                    log.warning("AI 额度恢复检查失败：%s", e)
                    return
                tries = self.store.bump_tries(p["key"], str(e))
                if tries >= 3:
                    self.store.set_result(p["key"], status="error", note=str(e))
                self.status["warn"] = str(e)
                log.warning("AI 分析 %s 失败：%s", p["key"], e)
                self.emit("analyzed", p["key"])
                if e.fatal:
                    return  # Key / 地址不对：别的也会失败，等用户改设置
                continue
            if self.status["quota_retry_at"]:
                self.store.x("DELETE FROM meta WHERE k IN ('quota_retry_at','quota_notified')")
                self.status["quota_retry_at"] = 0
                self._probe_index = 0
                log.info("AI 分析已恢复，继续处理待分析的帖子")
                self.emit("status")
            push = should_push(v, self.cfg.get("push_types") or [])
            note = v["reason"] if not push else ""
            if v["is_deal"] and not push:
                note = f"是优惠但类型是 {'、'.join(v['types'])}，没勾选推送"
            ev, links = None, []
            if v["is_deal"] and self._stock_on():
                links = order_links(p["body"] or "", v.get("order_url") or "")
                ev = self._quick_stock(p["key"], links, v.get("plan") or "")
                if push and ev["verdict"] == "out":
                    push, note = False, f"已售罄，没推送：{ev['reason']}（补货了会自动再推）"
            pushed = bool(p["pushed"])
            if push and self._too_old(p["created_at"], p["found_at"]):
                self.store.set_result(p["key"], status="stale", note=f"发布超过 {max_age:g} 小时，不推送",
                                      verdict=v, pushed=pushed)
                self.emit("analyzed", p["key"])
                continue
            if push and not pushed:
                pushed = self.push(p, v, ev)
            self.store.set_result(p["key"], status="deal" if v["is_deal"] else "not", note=note, verdict=v, pushed=pushed)
            if ev is not None and self.stock.needs_bypass(ev):
                self.stock.submit_slow(p["key"], links, v.get("plan") or "")  # 被 Cloudflare 拦住：后台请过盾服务再看
            log.info("%s %s → %s%s%s", p["key"], p["title"][:40] if p["title"] else "", "优惠" if v["is_deal"] else "不是优惠",
                     f"，{VERDICT_TEXT.get(ev['verdict'], '')}" if ev else "", "，已推送" if pushed else "")
            self.emit("analyzed", p["key"])

    # ================================================================ 库存
    def _stock_on(self) -> bool:
        return self.stock is not None and bool(self.cfg.get("stock_check"))

    def _quick_stock(self, key: str, links: list[str], plan: str) -> dict:
        """不找过盾服务、几秒钟内能出结果的核实（推送前做）。"""
        try:
            ev = self.stock.check(links, plan, use_bypass=False)
        except Exception as e:
            ev = {"url": links[0] if links else "", "verdict": "unknown", "method": "error", "snippet": "",
                  "reason": f"核实出错：{type(e).__name__}: {e}"}
        self.store.set_stock(key, ev["verdict"], qty=qty_of(ev), note=ev.get("reason") or "", url=ev.get("url") or "")
        return ev

    def apply_stock(self, key: str, ev: dict) -> None:
        """存下核实结果；原来售罄、现在有货的优惠（还没推过、类型勾选了）就推送「补货了」。后台线程也会调。"""
        p = self.store.post(key)
        if not p:
            return
        prev = p.get("stock")
        self.store.set_stock(key, ev["verdict"], qty=qty_of(ev), note=ev.get("reason") or "", url=ev.get("url") or "")
        v = verdict_of(p)
        if (p["status"] == "deal" and not p["pushed"] and prev == "out" and ev["verdict"] in ("in", "maybe")
                and should_push(v, self.cfg.get("push_types") or []) and not self._too_old(p["created_at"], p["found_at"])):
            if self.push(p, v, ev, restock=True):
                self.store.set_pushed(key, "补货了，已推送")
                log.info("%s 补货了，已推送", key)
        self.emit("analyzed", key)

    def recheck_stock(self, limit: int = 3) -> None:
        """24 小时内的优惠，每 30 分钟复查一次库存（推过的看有没有卖完，售罄的看有没有补货）。"""
        if not self._stock_on() or not self.cfg.get("stock_recheck"):
            return
        now = datetime.now(timezone.utc)
        since = (now - timedelta(hours=24)).replace(microsecond=0).isoformat()
        stale = (now - timedelta(minutes=30)).replace(microsecond=0).isoformat()
        rows = self.store.q("SELECT * FROM posts WHERE status='deal' AND found_at >= ? AND stock IS NOT NULL "
                            "AND stock_url != '' AND (stock_at IS NULL OR stock_at < ?) ORDER BY stock_at LIMIT ?",
                            (since, stale, limit))
        for p in rows:
            if self.stopping.is_set():
                return
            v = verdict_of(p)
            links = order_links(p["body"] or "", v.get("order_url") or "")
            ev = self.stock.check(links, v.get("plan") or "", use_bypass=False)
            if self.stock.needs_bypass(ev) and self.stock.submit_slow(p["key"], links, v.get("plan") or ""):
                self.store.set_stock(p["key"], p.get("stock") or "unknown", qty=p.get("stock_qty"),
                                     note=p.get("stock_note") or "", url=p.get("stock_url") or "")  # 只更新时间，结果等后台
                continue
            self.apply_stock(p["key"], ev)

    def push(self, p: dict, v: dict, ev: dict | None = None, *, restock: bool = False) -> bool:
        head = ("补货了：" if restock else "") + (v["headline"] or p["title"] or "新的 VPS 优惠")
        stock = ""
        if ev and ev.get("verdict") in ("in", "maybe"):
            q = qty_of(ev)
            stock = VERDICT_TEXT[ev["verdict"]] + (f"（剩 {q} 个）" if q else "")
        sub = " · ".join(x for x in (v["provider"] or p["author"], v["price"], stock) if x)
        first_line = (v["summary"] or "").splitlines()[0] if v["summary"] else ""
        return self.notifier.show(head, [sub, first_line], attribution=p["source"])

    # ================================================================ 给设置窗口「测试 AI」用
    def sample_post(self) -> dict | None:
        items = lethtml.parse_rss(self.client.get("/categories/offers/feed.rss"))
        if not items:
            return None
        it = max(items, key=lambda x: x["id"])
        return {"title": it["title"], "body": it.get("extract_md") or it.get("body_md") or "", "author": it.get("author") or "",
                "source": "新帖", "url": it["url"]}


def verdict_of(post: dict) -> dict:
    try:
        return json.loads(post.get("verdict") or "{}") or {}
    except ValueError:
        return {}
