"""OpenAI 兼容接口：地址自动补 /v1、取模型列表、连通测试、不支持的参数自动去掉。"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from letradar.ai import AIError, api_base, list_models, ping  # noqa: E402


@pytest.mark.parametrize("raw, want", [
    ("https://api.deepseek.com", "https://api.deepseek.com/v1"),
    ("https://api.deepseek.com/", "https://api.deepseek.com/v1"),
    ("api.deepseek.com", "https://api.deepseek.com/v1"),
    ("https://api.openai.com/v1/", "https://api.openai.com/v1"),
    ("https://api.siliconflow.cn/v1/chat/completions", "https://api.siliconflow.cn/v1"),
    ("https://open.bigmodel.cn/api/paas/v4", "https://open.bigmodel.cn/api/paas/v4"),
    ("https://generativelanguage.googleapis.com/v1beta/openai/", "https://generativelanguage.googleapis.com/v1beta/openai"),
    ("https://dashscope.aliyuncs.com/compatible-mode/v1/models", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    ("https://proxy.example.com#", "https://proxy.example.com"),
    ("  ", ""),
])
def test_api_base(raw, want):
    assert api_base(raw) == want


class _Srv(BaseHTTPRequestHandler):
    strict = False  # 像 OpenAI 推理模型：不认 max_tokens、不能改 temperature
    seen: list = []

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer good":
            return self._send(401, {"error": "bad key"})
        if self.path == "/v1/models":
            return self._send(200, {"object": "list", "data": [{"id": "qwen-max"}, {"id": "deepseek-chat"}, {"id": "DeepSeek-R1"}]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Srv.seen.append(body)
        if self.headers.get("Authorization") != "Bearer good":
            return self._send(401, {"error": "bad key"})
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": "not found"})
        if body.get("model") == "nope":
            return self._send(404, {"error": "model not found"})
        if body.get("model") == "empty-account":
            return self._send(402, {"error": {"type": "quota_exceeded", "message": "You exceeded your current quota"}})
        if _Srv.strict and "max_tokens" in body:
            return self._send(400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."}})
        self._send(200, {"model": body["model"], "choices": [{"message": {"content": "OK"}}]})

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


@pytest.fixture
def srv():
    s = ThreadingHTTPServer(("127.0.0.1", 0), _Srv)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"  # 只给域名：应该自动补 /v1
    s.shutdown()
    _Srv.strict = False
    _Srv.seen = []


def test_list_models(srv):
    assert list_models(srv, "good") == ["deepseek-chat", "DeepSeek-R1", "qwen-max"]
    with pytest.raises(AIError, match="API Key"):
        list_models(srv, "bad")
    with pytest.raises(AIError, match="404"):
        list_models(srv + "/other#", "good")


def test_ping_and_param_fallback(srv):
    r = ping(srv, "good", "deepseek-chat")
    assert r["reply"] == "OK" and r["model"] == "deepseek-chat" and r["ms"] >= 0
    _Srv.strict = True
    assert ping(srv, "good", "o4-mini")["reply"] == "OK"
    assert "max_completion_tokens" in _Srv.seen[-1] and "max_tokens" not in _Srv.seen[-1]
    with pytest.raises(AIError, match="模型名"):
        ping(srv, "good", "nope")


def test_quota_response_reaches_windows_toast_without_opening_a_link(srv, tmp_path):
    from types import SimpleNamespace
    from letradar.ai import Analyzer
    from letradar.notify import Notifier
    from tests.fakes import ago
    from tests.test_watcher import make

    w, _, _, _ = make(tmp_path, [])
    w.cfg.update({"ai_base_url": srv, "ai_api_key": "good", "ai_model": "empty-account"})
    w.analyzer = Analyzer(w.cfg)
    w.store.add_post({"key": "d1", "status": "pending", "body": "VPS $5", "created_at": ago()})
    sent = []
    w.notifier = Notifier.__new__(Notifier)
    w.notifier.toaster = SimpleNamespace(show_toast=sent.append)
    w.notifier.fallback = None
    w.check_once()
    w.check_once()
    assert len(_Srv.seen) == len(sent) == 1 and sent[0].launch_action == "letradar://show"
    assert w.store.post("d1")["status"] == "pending" and w.status["quota_retry_at"]


@pytest.mark.parametrize("price, want", [
    ("$10/年", 10), ("$12/Year", 12), ("€3/月", 41.04), ("$39/月", 468), ("$5/5年", 1), ("$7.5/季", 30),
    ("£2/mo", 32.16), ("¥99/年", 14.36), ("99元/年", 14.36), ("$20/半年", 40), ("$49 年付", 49),
    ("35% off", None), ("", None), ("$15", None), ("₹500/月", None),
])
def test_price_per_year(price, want):
    from letradar.ai import price_per_year
    got = price_per_year(price)
    assert (got is None and want is None) or abs(got - want) < 0.01, (price, got)


def test_snippet_and_why():
    from letradar.webapi import _snippet, _why
    body = "> **Quote:** someone said\n\n![img](x.png)\n**FLASH:** 4GB [VPS](https://x) for $12/yr, code CM26\nmore"
    assert _snippet(body) == "FLASH: 4GB VPS for $12/yr, code CM26"
    assert _why({"status": "deal", "pushed": 0}) == "type" and _why({"status": "deal", "pushed": 1}) == ""
    assert _why({"status": "skipped", "pushed": 0}) == "skipped" and _why({"status": "pending", "pushed": 0}) == ""
