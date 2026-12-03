"""AI 返回解析、推送判断、真实 HTTP 调用（本地假接口）、解析器、开机自启。"""
import json
import os
import sys
import tempfile
import threading
import uuid
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["LETRADAR_HOME"] = tempfile.mkdtemp(prefix="letradar-test-")

from letradar import autostart, lethtml  # noqa: E402
from letradar.ai import AIError, Analyzer, normalize, parse_json, should_push  # noqa: E402
from letradar.config import Config  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def test_parse_json_variants():
    assert parse_json('{"is_deal": true}') == {"is_deal": True}
    assert parse_json('<think>想一想</think>```json\n{"is_deal": false, "x": 1}\n```')["x"] == 1
    try:
        parse_json("不是 JSON")
        raise AssertionError
    except AIError:
        pass


def test_normalize_and_push():
    v = normalize({"is_deal": "true", "types": ["VPS", "Shared"], "headline": "x" * 200})
    assert v["is_deal"] and v["types"] == ["VPS"] and len(v["headline"]) == 80
    assert normalize({"is_deal": True, "types": []})["types"] == ["其他"]
    assert should_push(v, ["VPS"]) and not should_push(v, ["独立服务器"])
    assert not should_push(normalize({"is_deal": False, "types": ["VPS"]}), ["VPS"])


class _AI(BaseHTTPRequestHandler):
    reject_json_mode = False
    last = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _AI.last = {"path": self.path, "auth": self.headers.get("Authorization"), "body": body}
        if self.headers.get("Authorization") != "Bearer good":
            return self._send(401, {"error": "bad key"})
        if _AI.reject_json_mode and "response_format" in body:
            return self._send(400, {"error": "response_format not supported"})
        content = json.dumps({"is_deal": True, "types": ["VPS"], "provider": "HostA", "headline": "1G VPS 年付 $10",
                              "price": "$10/年", "summary": "1C1G 20G", "reason": "有价格"}, ensure_ascii=False)
        self._send(200, {"choices": [{"message": {"content": content}}]})

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


def test_analyzer_http_roundtrip():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _AI)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"))
        cfg.update({"ai_base_url": f"http://127.0.0.1:{srv.server_port}/v1/", "ai_api_key": "good", "ai_model": "m"})
        a = Analyzer(cfg)
        v = a.analyze(title="t", body="1GB VPS $10/yr", author="HostA", source="新帖")
        assert v["is_deal"] and v["price"] == "$10/年"
        assert _AI.last["path"] == "/v1/chat/completions" and _AI.last["body"]["model"] == "m"
        _AI.reject_json_mode = True  # 不支持 JSON 模式的接口：自动去掉再试
        assert a.analyze(title="t", body="b", author="a", source="s")["is_deal"]
        assert "response_format" not in _AI.last["body"]
        cfg.update({"ai_api_key": "bad"})
        try:
            a.analyze(title="t", body="b", author="a", source="s")
            raise AssertionError
        except AIError as e:
            assert e.fatal and "API Key" in str(e)
    finally:
        srv.shutdown()
        _AI.reject_json_mode = False


def test_parse_real_megathread_comment():
    """2026 黑五 Megathread 里管理员代发的真实闪购帖。"""
    html = open(os.path.join(HERE, "fixtures", "megathread_admin_deal.html"), encoding="utf-8").read()
    c = lethtml.parse_comments(html)[0]
    assert c["roles"] == ["Administrator"] and "$" in c["extract_md"]


def test_autostart_roundtrip():
    key = rf"Software\LetRadarTest-{uuid.uuid4().hex[:8]}"
    try:
        assert not autostart.is_enabled(key)
        autostart.set_enabled(True, key)
        assert autostart.is_enabled(key)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            assert "--tray" in winreg.QueryValueEx(k, "LetRadar")[0]
        autostart.set_enabled(False, key)
        assert not autostart.is_enabled(key)
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("✓", name)
