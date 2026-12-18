"""日志里出现过的几类报错：论坛临时连不上、AI 输出被截断、写日志时编码出错。"""
import io
import json
import logging
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("LETRADAR_HOME", tempfile.mkdtemp(prefix="letradar-test-"))

from letradar.ai import AIError, AIQuotaError, Analyzer, _check  # noqa: E402
from letradar.fetch import LetClient, NotFound, Unreachable  # noqa: E402


class _Resp:
    def __init__(self, code, text="ok", url="https://lowendtalk.com/x"):
        self.status_code, self.text, self.url = code, text, url


@pytest.mark.parametrize("status, text", [
    (402, '{"error":{"message":"You exceeded your current quota","type":"quota_exceeded"}}'),
    (402, "Payment required"),
    (429, '{"error":{"code":"insufficient_quota"}}'),
    (403, '{"error":{"type":"quota_exceeded"}}'),
    (400, "账户余额不足"),
])
def test_ai_quota_error_has_safe_message(status, text):
    with pytest.raises(AIQuotaError, match="额度不足") as exc:
        _check(_Resp(status, text + " private"), "http://localhost")
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("status, text", [
    (429, '{"error":{"code":"rate_limit_exceeded","message":"Requests per minute exceeded"}}'),
    (429, "Quota exceeded for requests per minute"),
    (401, "Invalid API key"),
    (400, "超过输出额度"),
])
def test_rate_limit_and_other_errors_are_not_quota(status, text):
    with pytest.raises(AIError) as exc:
        _check(_Resp(status, text), "http://localhost")
    assert not isinstance(exc.value, AIQuotaError)


class _CurlErr(Exception):
    code = 35


class _Sess:
    def __init__(self, seq):
        self.seq, self.calls = list(seq), 0

    def get(self, url, **kw):
        self.calls += 1
        x = self.seq.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


def _client(seq):
    c = LetClient(min_interval=0)
    c.retry_delays = (0, 0)
    s = _Sess(seq)
    c._sess = lambda: s
    return c, s


def test_transient_errors_are_retried():
    c, s = _client([_Resp(525), _CurlErr("ssl"), _Resp(200, "fine")])
    assert c.get("/categories/offers") == "fine" and s.calls == 3


def test_404_is_not_found_and_not_retried():
    c, s = _client([_Resp(404, "Discussion Not Found")])
    with pytest.raises(NotFound, match="404"):
        c.get("/discussion/1/x/p9")
    assert s.calls == 1


def test_still_failing_becomes_unreachable_with_chinese_reason():
    c, _ = _client([_Resp(525), _Resp(525), _Resp(525)])
    with pytest.raises(Unreachable, match="Cloudflare"):
        c.get("/categories/offers")
    c, _ = _client([_CurlErr("x"), _CurlErr("x"), _CurlErr("x")])
    with pytest.raises(Unreachable, match="SSL 握手被断开"):
        c.get("/categories/offers")


def test_watcher_logs_one_warning_not_traceback(caplog):
    from tests.fakes import FakeAnalyzer, FakeNotifier
    from letradar.config import Config
    from letradar.store import Store
    from letradar.watcher import Watcher

    class Down:
        def get(self, path):
            raise Unreachable("HTTP 525，Cloudflare 连不上论坛服务器，重试 2 次都没成功")
    tmp = tempfile.mkdtemp()
    w = Watcher(Config(os.path.join(tmp, "c.json")), Store(os.path.join(tmp, "s.db")), Down(), FakeAnalyzer(), FakeNotifier())
    with caplog.at_level(logging.INFO):
        w.check_once()
    assert "暂时连不上" in w.status["error"] and w.status["state"] == "error"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR] and not any(r.exc_info for r in caplog.records)


class _AI(BaseHTTPRequestHandler):
    mode = "think-then-answer"
    bodies: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _AI.bodies.append(body)
        answer = json.dumps({"is_deal": True, "types": ["独立服务器"], "provider": "xHosts", "headline": "独服 £28/月",
                             "price": "£28/月", "summary": "", "reason": "有价格"}, ensure_ascii=False)
        if _AI.mode == "always-cut" or ("max_tokens" in body and _AI.mode == "think-then-answer"):
            msg, finish = {"content": "", "reasoning_content": "想了很久……"}, "length"  # 思考用完了额度
        else:
            msg, finish = {"content": answer}, "stop"
        b = json.dumps({"choices": [{"message": msg, "finish_reason": finish}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


@pytest.fixture
def ai():
    s = ThreadingHTTPServer(("127.0.0.1", 0), _AI)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    _AI.bodies = []
    yield Analyzer({"ai_base_url": f"http://127.0.0.1:{s.server_port}", "ai_api_key": "k", "ai_model": "step-5-preview"})
    s.shutdown()
    _AI.mode = "think-then-answer"


def test_truncated_reasoning_retries_without_limit(ai):
    v = ai.analyze(title="t", body="E3 dedicated £28/mo", author="xHosts", source="新帖")
    assert v["is_deal"] and v["price"] == "£28/月"
    assert _AI.bodies[0]["max_tokens"] == 4096 and "max_tokens" not in _AI.bodies[1]


def test_still_truncated_gives_clear_error(ai):
    _AI.mode = "always-cut"
    with pytest.raises(AIError, match="截断"):
        ai.analyze(title="t", body="b", author="a", source="s")


def test_logging_errors_never_reach_business_code():
    """控制台是 GBK 时写 £ 会出错：打包后的程序不往控制台写，而且出错只丢这一条，不往外抛。"""
    from letradar import app
    old = logging.raiseExceptions
    try:
        app.setup_logging(__import__("collections").deque(maxlen=10))
        assert logging.raiseExceptions is False
        gbk = logging.StreamHandler(io.TextIOWrapper(io.BytesIO(), encoding="gbk"))
        lg = logging.getLogger("letradar.test.gbk")
        lg.addHandler(gbk)
        lg.warning("AI 没按要求返回 JSON：£28/月")  # 不应该抛异常
        lg.removeHandler(gbk)
    finally:
        for h in list(logging.getLogger().handlers):
            if not isinstance(h, logging.StreamHandler) or getattr(h, "baseFilename", None):
                logging.getLogger().removeHandler(h)
        logging.raiseExceptions = old
