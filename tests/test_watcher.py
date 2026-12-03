"""监控逻辑：第一次只记不推、新帖、楼主回复、Megathread、补翻页、太旧不推、AI 没配好先攒着。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["LETRADAR_HOME"] = tempfile.mkdtemp(prefix="letradar-test-")

from tests.fakes import FakeAnalyzer, FakeClient, FakeNotifier, FakeStock, ago, comment, listing, page, rss  # noqa: E402
from letradar.config import Config  # noqa: E402
from letradar.store import Store  # noqa: E402
from letradar.watcher import Watcher  # noqa: E402

MEGA = {"id": 900, "title": "[MEGATHREAD + FLASH SALE] Black Friday 2026", "author": "admin", "count": 5000,
        "category": "Announcements", "announcement": True}


def make(tmp, offers, site=(), rss_items=(), stock=None):
    cfg = Config(os.path.join(tmp, "config.json"))
    store = Store(os.path.join(tmp, "state.db"))
    c = FakeClient()
    c.pages["/categories/offers/feed.rss"] = rss(list(rss_items))
    c.pages["/categories/offers"] = listing(offers)
    c.pages["/discussions"] = listing(list(site))
    a, n = FakeAnalyzer(), FakeNotifier()
    return Watcher(cfg, store, c, a, n, stock=stock), c, a, n


def run_twice(w):
    w.check_once()  # 第一次：只记基线
    w.check_once()


def test_first_run_records_without_pushing():
    tmp = tempfile.mkdtemp()
    offers = [{"id": 100, "title": "Old VPS deal", "author": "p", "count": 3}]
    w, c, a, n = make(tmp, offers, [MEGA], [{"id": 100, "title": "Old VPS deal", "author": "p", "body": "1GB VPS $10/yr"}])
    w.check_once()
    assert w.store.meta("baseline_done") and n.shown == [] and a.seen == []
    assert w.store.thread(900)["kind"] == "mega" and w.store.thread(100)["kind"] == "offer"
    assert int(w.store.meta("max_offer_id")) == 100


def test_new_thread_pushed_and_type_filter():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    new = [{"id": 101, "title": "Cheap KVM VPS $10/yr", "author": "hostA", "body": "<b>1GB VPS</b> $10/yr <a href='https://a.com/order'>Order</a>"},
           {"id": 102, "title": "Dedicated sale", "author": "hostB", "body": "E3 Dedicated $30/mo"}]
    c.pages["/categories/offers/feed.rss"] = rss(new)
    c.pages["/categories/offers"] = listing([{"id": 102, "title": "Dedicated sale", "author": "hostB", "count": 0},
                                             {"id": 101, "title": "Cheap KVM VPS $10/yr", "author": "hostA", "count": 0},
                                             {"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    assert [x[2] for x in n.shown] == ["https://lowendtalk.com/discussion/101/x"], n.shown
    assert w.store.post("d102")["status"] == "deal" and not w.store.post("d102")["pushed"]  # 独服默认不推
    assert "没勾选推送" in w.store.post("d102")["note"]
    # 再跑一次不重复推送
    w.check_once()
    assert len(n.shown) == 1


def test_new_thread_without_rss_reads_first_page():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    c.pages["/categories/offers"] = listing([{"id": 105, "title": "NAT VPS promo", "author": "natco", "count": 0}])
    c.pages["/discussion/105/x/p1"] = page("NAT VPS promo", [], op=("natco", "NAT VPS 512MB $5/yr"))
    w.check_once()
    assert len(n.shown) == 1 and "NAT VPS 512MB" in a.seen[0]


def test_op_reply_in_offer_thread():
    """楼主回帖加方案：推；别人回帖、楼主没写价格的回帖：不交给 AI。"""
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 200, "title": "HostX VPS", "author": "hostx", "count": 10}])
    c.pages["/discussion/200/x/p1"] = page("HostX VPS", [comment(5000 + i, "u", "hi") for i in range(10)])
    run_twice(w)
    # 第二次运行时评论数没变：还没记最新评论 ID
    assert w.store.thread(200)["last_comment_id"] is None
    c.pages["/categories/offers"] = listing([{"id": 200, "title": "HostX VPS", "author": "hostx", "count": 13}])
    c.pages["/discussion/200/x/p1"] = page("HostX VPS", [comment(5000 + i, "u", "hi") for i in range(10)] + [
        comment(5010, "someone", "is this VPS $10 still there?"),
        comment(5011, "hostx", "Restocked! New plan: 2GB VPS $18/yr"),
        comment(5012, "hostx", "Thanks everyone"),
    ])
    w.check_once()
    assert w.store.thread(200)["last_comment_id"] == 5012
    assert w.store.post("c5010") is None
    assert w.store.post("c5011")["status"] == "deal" and w.store.post("c5011")["pushed"]
    assert w.store.post("c5012")["status"] == "skipped"
    assert n.shown[0][3] == "楼主回复"
    # 之后用 getnew 增量拿
    c.pages["/categories/offers"] = listing([{"id": 200, "title": "HostX VPS", "author": "hostx", "count": 14}])
    c.pages["/discussion/getnew/200/5012?DeliveryType=VIEW"] = "<ul>" + comment(5020, "hostx", "Flash: 4GB VPS $25/yr") + "</ul>"
    w.check_once()
    assert w.store.post("c5020")["pushed"] and len(n.shown) == 2


def test_megathread_provider_and_staff_only():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [], [MEGA])
    c.pages["/discussion/900/x/p167"] = page(MEGA["title"], [comment(8000, "x", "old")])
    run_twice(w)
    c.pages["/discussions"] = listing([{**MEGA, "count": 5004}])
    c.pages["/discussion/900/x/p167"] = page(MEGA["title"], [comment(8000 + i, "x", "old") for i in range(4)] + [
        comment(8100, "FAT32", "FLASH SALE: HostY 1GB VPS $9/yr code FLASH", roles=("Administrator",)),
        comment(8101, "HostZ", "Our KVM VPS $12/yr is live", roles=("Member", "PatronProvider")),
        comment(8102, "randomguy", "anyone know a VPS $5?"),
        comment(8103, "Squad", "Next flash sale in 10 minutes!", roles=("Member", "MegathreadSquad")),
    ])
    w.check_once()
    keys = {p["key"]: p for p in w.store.recent(pushed_only=False)}
    assert keys["c8100"]["pushed"] and keys["c8101"]["pushed"]
    assert "c8102" not in keys and keys["c8103"]["status"] == "skipped"
    assert all(x[3] == "Megathread" for x in n.shown)


def test_megathread_off():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 1, "title": "a", "author": "p", "count": 0}], [MEGA])
    w.cfg.update({"watch_megathread": False})
    run_twice(w)
    assert w.store.thread(900) is None and "/discussions" not in c.calls


def test_stale_not_pushed():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 300, "title": "VPS", "author": "h", "count": 0}])
    w.check_once()
    c.pages["/categories/offers/feed.rss"] = rss([{"id": 301, "title": "VPS $3", "author": "h", "body": "VPS $3/mo", "created": ago(30)}])
    c.pages["/categories/offers"] = listing([{"id": 301, "title": "VPS $3", "author": "h", "count": 0}])
    w.check_once()
    assert w.store.post("d301")["status"] == "stale" and n.shown == [] and a.seen == []


def test_missing_max_id_treated_as_baseline():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 600, "title": "VPS $1", "author": "h", "count": 3}],
                      rss_items=[{"id": 600, "title": "VPS $1", "author": "h", "body": "VPS $1"}])
    w.store.set_meta("baseline_done", "x")  # 状态不完整
    w.check_once()
    assert w.store.post("d600") is None and n.shown == [] and int(w.store.meta("max_offer_id")) == 600


def test_old_new_thread_skips_comment_fetch():
    """长时间关机后再开：发现的「新帖」一楼已经太旧，就不去拉它的评论。"""
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 700, "title": "x", "author": "h", "count": 0}])
    w.check_once()
    c.pages["/categories/offers/feed.rss"] = rss([{"id": 701, "title": "VPS $2", "author": "h", "body": "VPS $2", "created": ago(50)}])
    c.pages["/categories/offers"] = listing([{"id": 701, "title": "VPS $2", "author": "h", "count": 40}])
    w.check_once()
    assert w.store.post("d701")["status"] == "stale"
    assert not any("701" in x and ("getnew" in x or "/x/p" in x) for x in c.calls)
    assert w.store.thread(701)["comment_count"] == 40 and w.store.thread(701)["last_comment_id"] is None


def test_waits_for_ai_config_then_analyzes():
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 400, "title": "x", "author": "h", "count": 0}])
    w.check_once()
    a.ready = False
    c.pages["/categories/offers/feed.rss"] = rss([{"id": 401, "title": "VPS deal", "author": "h", "body": "VPS $4/yr"}])
    c.pages["/categories/offers"] = listing([{"id": 401, "title": "VPS deal", "author": "h", "count": 0}])
    w.check_once()
    assert w.store.post("d401")["status"] == "pending" and "AI" in w.status["warn"]
    a.ready = True
    w.check_once()
    assert w.store.post("d401")["pushed"] and len(n.shown) == 1


def test_ai_error_retries_then_gives_up():
    from letradar.ai import AIError

    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 500, "title": "x", "author": "h", "count": 0}])
    w.check_once()

    def boom(**kw):
        raise AIError("超时")

    a.analyze = boom
    c.pages["/categories/offers"] = listing([{"id": 501, "title": "VPS $1", "author": "h", "count": 0}])
    c.pages["/discussion/501/x/p1"] = page("VPS $1", [], op=("h", "VPS $1/mo"))
    for _ in range(3):
        w.check_once()
    p = w.store.post("d501")
    assert p["status"] == "error" and p["tries"] == 3


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("✓", name)


def test_bumped_old_thread_op_reply_not_missed():
    """没记过的老帖被楼主新回复顶上来：上次检查后发的楼主回复要分析推送；更早的、别人的不算。"""
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()  # 基线只见过 100
    c.pages["/categories/offers"] = listing([
        {"id": 50, "title": "HostY VPS since 2024", "author": "hosty", "count": 35, "last": ago(0.01)},
        {"id": 100, "title": "Old", "author": "p", "count": 0},
    ])
    c.pages["/discussion/50/x/p2"] = page("HostY VPS since 2024", [
        comment(7001, "someone", "old chat", created=ago(30)),
        comment(7002, "hosty", "Last week restock VPS $5/yr", created=ago(3)),  # 上次检查之前：不算
        comment(7003, "buyer", "anyone got VPS $3/yr?", created=ago(0.01)),  # 不是楼主：不看
        comment(7004, "hosty", "Restocked! 2GB VPS $7/yr", created=ago(0.01)),
    ])
    w.check_once()
    assert "/discussion/50/x/p2" in c.calls and "/discussion/50/x/p1" not in c.calls  # 最后一页就翻到了上次检查之前
    assert w.store.post("c7004")["pushed"] and len(n.shown) == 1
    assert w.store.post("c7002") is None and w.store.post("c7003") is None
    assert w.store.thread(50)["last_comment_id"] == 7004  # 之后再有回复就走 getnew


def test_bumped_old_thread_quiet_since_last_check_not_fetched():
    """列表上最后回复时间在上次检查之前的老帖（比如别的帖子被删，它挤进了第一页）：不去翻。"""
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    c.pages["/categories/offers"] = listing([{"id": 60, "title": "Quiet VPS", "author": "q", "count": 12, "last": ago(30)},
                                             {"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    assert not any(x.startswith("/discussion/60/") for x in c.calls) and w.status["error"] == ""
    assert w.store.thread(60)["comment_count"] == 12


def test_new_megathread_staff_deal_not_missed():
    """新开的 Megathread 第一次出现：上次检查后管理员 / 商家发的闪购要看。"""
    tmp = tempfile.mkdtemp()
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}])
    w.check_once()
    c.pages["/discussions"] = listing([{"id": 950, "title": "Cyber Monday 2026 Megathread", "author": "admin", "count": 2,
                                        "category": "Announcements", "last": ago(0.01)}])
    c.pages["/discussion/950/x/p1"] = page("Cyber Monday 2026 Megathread", [
        comment(8001, "fan", "let's go VPS $1", created=ago(0.01)),
        comment(8002, "staff", "FLASH: 4GB VPS $12/yr, code CM26", roles=("Administrator",), created=ago(0.01)),
    ])
    w.check_once()
    assert w.store.post("c8002")["pushed"] and w.store.post("c8001") is None


ORDER = "<a href='https://bill.hosta.com/cart.php?a=add&pid=7'>Order now</a>"


def _new_deal(w, c, did=101, title="Cheap KVM VPS $10/yr"):
    c.pages["/categories/offers/feed.rss"] = rss([{"id": did, "title": title, "author": "hostA", "body": f"1GB VPS $10/yr {ORDER}"}])
    c.pages["/categories/offers"] = listing([{"id": did, "title": title, "author": "hostA", "count": 0}])
    w.check_once()


def test_sold_out_deal_not_pushed_then_restock_pushed():
    """下单页显示售罄：不推、记下原因；之后复查有货了，推一条「补货了」。"""
    from letradar.webapi import _why
    tmp = tempfile.mkdtemp()
    st = FakeStock("out")
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}], stock=st)
    w.check_once()
    _new_deal(w, c)
    p = w.store.post("d101")
    assert n.shown == [] and p["status"] == "deal" and p["stock"] == "out" and "已售罄" in p["note"], p
    assert st.checked[0] == (("https://bill.hosta.com/cart.php?a=add&pid=7",), False)  # 推送前只做快的核实，不找过盾服务
    assert _why(p) == "soldout"
    w.apply_stock("d101", {"url": "https://bill.hosta.com/cart.php?a=add&pid=7", "verdict": "in", "method": "whmcs-qty",
                           "snippet": "KVM：5 Available", "reason": "还剩 5 个"})
    p = w.store.post("d101")
    assert p["pushed"] and p["stock"] == "in" and p["stock_qty"] == 5 and len(n.shown) == 1
    assert n.shown[0][0].startswith("补货了") and "有货（剩 5 个）" in n.shown[0][1][0], n.shown


def test_blocked_order_page_pushes_now_and_checks_in_background():
    """下单页被 Cloudflare 拦住：库存未知照推（不漏），同时交给后台过盾核实。"""
    tmp = tempfile.mkdtemp()
    st = FakeStock("unknown", "blocked")
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}], stock=st)
    w.check_once()
    _new_deal(w, c)
    assert len(n.shown) == 1 and w.store.post("d101")["stock"] == "unknown" and st.slow == ["d101"]
    w.apply_stock("d101", {"url": "u", "verdict": "out", "method": "page-text", "snippet": "", "reason": "缺货"})
    assert w.store.post("d101")["stock"] == "out" and len(n.shown) == 1  # 推过了，卖完只更新状态


def test_stock_check_off_and_recheck():
    tmp = tempfile.mkdtemp()
    st = FakeStock("in")
    w, c, a, n = make(tmp, [{"id": 100, "title": "Old", "author": "p", "count": 0}], stock=st)
    w.cfg.update({"stock_check": False})
    w.check_once()
    _new_deal(w, c)
    assert st.checked == [] and len(n.shown) == 1 and w.store.post("d101")["stock"] is None
    w.cfg.update({"stock_check": True})
    _new_deal(w, c, did=102, title="Another VPS $12/yr")
    assert w.store.post("d102")["stock"] == "in"
    w.store.x("UPDATE posts SET stock_at='2000-01-01T00:00:00+00:00' WHERE key='d102'")  # 30 分钟前查的
    n_checked = len(st.checked)
    w.recheck_stock()
    assert len(st.checked) == n_checked + 1 and w.store.post("d102")["stock_at"] > "2000"
