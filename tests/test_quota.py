"""模拟额度用尽、进程重启和额度恢复，不访问实际 AI 接口。"""
from types import SimpleNamespace
from unittest.mock import Mock

from letradar.ai import AIError, AIQuotaError
from letradar.watcher import QUOTA_RETRY_SEC, Watcher
from letradar.webapi import Api
from tests.fakes import FakeStock, ago
from tests.test_watcher import _new_deal, make


def _post(store, key, created_at, **extra):
    store.add_post({"key": key, "created_at": created_at, "title": key, "body": "VPS $12/yr",
                    "source": "楼主回复", "status": "pending", **extra})


def test_quota_keeps_collecting_and_resumes_after_restart(tmp_path, monkeypatch):
    clock = Mock(return_value=1000)
    monkeypatch.setattr("letradar.watcher.time.time", clock)
    stock = FakeStock()
    w, c, a, n = make(tmp_path, [], stock=stock)
    w.cfg.update({"ai_base_url": "http://localhost", "ai_api_key": "test", "ai_model": "test"})
    w.check_once()
    analyze = a.analyze
    blocked = a.analyze = Mock(side_effect=AIQuotaError("额度不足"))
    _new_deal(w, c)
    _new_deal(w, c, did=102, title="Dedicated $20")
    assert blocked.call_count == 1 and len(n.shown) == 1 and "额度不足" in n.shown[0][0]
    assert not stock.checked and w.status["error"] == ""
    assert len(w.store.pending()) == 2 and all(p["tries"] == 0 for p in w.store.pending())
    ui = Api(SimpleNamespace(watcher=w, store=w.store, cfg=w.cfg, version=1)).state()
    assert ui["pending"] == 2 and ui["quota_retry_at"] == 1000 + QUOTA_RETRY_SEC

    # 重开同一数据库。冷却期间不探测，探测仍失败也不反复弹通知。
    w.store.conn.close()
    w, _, _, _ = make(tmp_path, [], stock=stock)
    w.analyzer, w.notifier = a, n
    w.check_once()
    assert blocked.call_count == 1
    for i in range(1, 5):
        clock.return_value = 1000 + i * QUOTA_RETRY_SEC
        w.check_once()
        assert blocked.call_count == i + 1 and len(n.shown) == 1
        assert len(w.store.pending()) == 2 and w.store.post("d101")["tries"] == 0

    # 用真实待分析项探测成功后，后续记录仍走类型和库存筛选，整批不会重复推送。
    a.analyze = analyze
    clock.return_value += QUOTA_RETRY_SEC
    w.check_once()
    w.check_once()
    assert not w.status["quota_retry_at"] and not w.store.meta("quota_notified")
    assert len(a.seen) == len(stock.checked) == 2 and not w.store.pending()
    assert w.store.post("d101")["pushed"] and not w.store.post("d102")["pushed"]
    assert len(n.shown) == 2 and n.shown[1][0] == "Cheap KVM VPS $10/yr"

    a.analyze = blocked
    _post(w.store, "another", ago())
    w.check_once()
    assert len(n.shown) == 3 and "额度不足" in n.shown[-1][0]


def test_manual_check_skips_cooldown_and_failed_alert_is_retried(tmp_path):
    w, _, a, n = make(tmp_path, [])
    _post(w.store, "waiting", ago(), tries=1)
    analyze, show = a.analyze, n.show
    a.analyze = Mock(side_effect=AIQuotaError("额度不足"))
    n.show = Mock(return_value=False)
    w.analyze_pending()
    assert not w.store.meta("quota_notified")
    n.show = show
    w.check_now()
    w.analyze_pending()
    w.analyze_pending()
    assert a.analyze.call_count == 2 and len(n.shown) == 1
    assert w.store.post("waiting")["tries"] == 1
    a.analyze = analyze
    w.check_now()
    w.analyze_pending()
    assert w.store.post("waiting")["pushed"] and not w.status["quota_retry_at"]


def test_waiting_records_expire_without_ai_calls(tmp_path):
    w, _, a, n = make(tmp_path, [])
    _post(w.store, "date", ago())
    _post(w.store, "no-date", None)
    a.analyze = Mock(side_effect=AIQuotaError("额度不足"))
    w.analyze_pending()
    w.store.x("UPDATE posts SET created_at=? WHERE key='date'", (ago(25),))
    w.store.x("UPDATE posts SET found_at=? WHERE key='no-date'", (ago(25),))
    w.analyze_pending()
    assert not w.store.pending()
    w.check_now()
    w.analyze_pending()
    assert a.analyze.call_count == len(n.shown) == 1
    assert all(p["status"] == "stale" for p in w.store.recent(pushed_only=False))


def test_interrupted_quota_probe_leaves_queue_intact(tmp_path):
    w, _, a, n = make(tmp_path, [])
    for i in range(3):
        _post(w.store, str(i), ago(i + 1))
    analyze = a.analyze
    a.analyze = Mock(side_effect=[AIQuotaError("额度不足"), AIError("超时")])
    w.analyze_pending()
    w.check_now()
    w.analyze_pending()
    w.analyze_pending()
    assert "重试失败" in w.status["warn"] and a.analyze.call_count == 2
    assert len(w.store.pending()) == 3 and all(p["tries"] == 0 for p in w.store.pending())
    a.analyze = analyze
    w.check_now()
    w.analyze_pending()
    assert not w.status["warn"] and not w.status["quota_retry_at"]
    assert len(n.shown) == 4


def test_recovery_does_not_repeat_notifications_or_push_expired_deals(tmp_path):
    w, _, a, n = make(tmp_path, [])
    _post(w.store, "already-sent", ago(2), pushed=1)
    _post(w.store, "expiring", ago(0.1))
    actual = a.analyze
    a.analyze = Mock(side_effect=AIQuotaError("额度不足"))
    w.analyze_pending()

    def slow_analysis(**post):
        if post["title"] == "expiring":
            # 模拟等待分析结果时超过用户设定的时限。
            w.cfg.update({"max_age_hours": 0.05})
        return actual(**post)

    a.analyze = slow_analysis
    w.check_now()
    w.analyze_pending()
    assert len(n.shown) == 1 and "额度不足" in n.shown[0][0]
    assert w.store.post("already-sent")["pushed"]
    assert w.store.post("expiring")["status"] == "stale"


def test_bad_first_post_does_not_block_recovery(tmp_path):
    w, _, a, n = make(tmp_path, [])
    _post(w.store, "invalid", ago(2))
    _post(w.store, "ok", ago(1))
    analyze = a.analyze
    a.analyze = Mock(side_effect=AIQuotaError("额度不足"))
    w.analyze_pending()

    def reply(**post):
        if post["title"] == "invalid":
            raise AIError("AI 没按要求返回 JSON")
        return analyze(**post)

    a.analyze = reply
    for _ in range(2):
        w.check_now()
        w.analyze_pending()
    assert w.store.post("ok")["pushed"] and not w.status["quota_retry_at"]
    assert w.store.post("invalid")["tries"] == 1 and len(n.shown) == 2


def test_upgrade_recovers_only_recent_unpushed_quota_errors(tmp_path):
    w, c, a, n = make(tmp_path, [])
    note = 'AI 接口出错（HTTP 402）：{"error":{"message":"You exceeded your current quota","type":"quota_exceeded"}}'
    recent = ago(3)
    for key in ("recent", "old", "sent", "partial", "timeout", "limit", "truncated"):
        _post(w.store, key, ago(30) if key == "old" else recent, status="pending" if key == "partial" else "error",
              note={"timeout": "超时", "limit": "AI 接口出错（HTTP 429）：rate_limit_exceeded",
                    "truncated": "AI 的输出被截断了：模型思考太长、用完了输出额度"}.get(key, note),
              pushed=int(key == "sent"), tries=2 if key == "partial" else 3)
    updated = Watcher(w.cfg, w.store, c, a, n)
    assert {p["key"] for p in w.store.pending()} == {"recent", "partial"}
    assert all(p["created_at"] == recent and p["tries"] == 0 for p in w.store.pending())
    updated.analyze_pending()
    Watcher(w.cfg, w.store, c, a, n).analyze_pending()
    assert len(n.shown) == 2 and w.store.post("sent")["pushed"]
    assert all(w.store.post(key)["status"] == "error" for key in ("old", "timeout", "limit", "truncated"))
