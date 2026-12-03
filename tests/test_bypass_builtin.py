"""内置过盾服务：外部地址优先、内置没运行时说清楚、找浏览器。不在测试里真开浏览器。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from letradar.bypass_builtin import find_browser  # noqa: E402
from letradar.stock import StockChecker  # noqa: E402


class _B:
    def __init__(self, url="", state=""):
        self.url, self.state = url, state


def test_external_url_wins_then_builtin():
    c = StockChecker({"cf_bypass_url": "http://10.0.0.2:18191/", "cf_bypass_builtin": True})
    c.builtin = _B("http://127.0.0.1:5000")
    assert c.bypass_url() == "http://10.0.0.2:18191"
    c = StockChecker({"cf_bypass_url": "", "cf_bypass_builtin": True})
    c.builtin = _B("http://127.0.0.1:5000")
    assert c.bypass_url() == "http://127.0.0.1:5000"
    c = StockChecker({"cf_bypass_url": "", "cf_bypass_builtin": False})
    c.builtin = _B("http://127.0.0.1:5000")
    assert c.bypass_url() == ""


def test_test_bypass_explains_when_nothing_running():
    c = StockChecker({"cf_bypass_url": "", "cf_bypass_builtin": True})
    c.builtin = _B("", "没找到 Brave / Chrome / Edge，用不了")
    r = c.test_bypass()
    assert not r["ok"] and "没找到" in r["error"]


def test_find_browser_returns_existing_file_or_none():
    b = find_browser()
    assert b is None or os.path.isfile(b)


def test_config_migrates_old_local_service_dir(tmp_path):
    import json
    from letradar.config import Config
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"ai_model": "m", "cf_bypass_dir": r"D:\project\cf-bypass", "cf_bypass_url": "http://127.0.0.1:18191"}), encoding="utf-8")
    c = Config(str(p))
    assert c.get("cf_bypass_url") == "" and c.get("ai_model") == "m" and c.get("cf_bypass_builtin") is True
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert "cf_bypass_dir" not in saved and saved["cf_bypass_url"] == "" and saved["ai_model"] == "m"
    # 外部地址不是那个本机旧地址：保留
    p.write_text(json.dumps({"cf_bypass_dir": "x", "cf_bypass_url": "http://10.0.0.2:18191"}), encoding="utf-8")
    assert Config(str(p)).get("cf_bypass_url") == "http://10.0.0.2:18191"


def test_real_config_with_builtin_flag(tmp_path):
    """用真的 Config（不是 dict）走一遍：get 带默认值、外部地址为空时用内置的。"""
    from letradar.config import Config
    c = Config(str(tmp_path / "c.json"))
    assert c.get("cf_bypass_builtin", True) is True and c.get("no_such_key", 5) == 5
    sc = StockChecker(c)
    sc.builtin = _B("http://127.0.0.1:5000")
    assert sc.bypass_url() == "http://127.0.0.1:5000"
