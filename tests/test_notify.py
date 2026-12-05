"""系统通知使用 Windows 协议启动程序，覆盖真实 ShellExecute 启动与打包路径。"""
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace
import uuid
import winreg

import pytest

from letradar import notify


@pytest.fixture
def protocol(monkeypatch):
    name = "letradar-test-" + uuid.uuid4().hex
    monkeypatch.setattr(notify, "PROTOCOL", name)
    yield name
    root = rf"Software\Classes\{name}"
    for suffix in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, root + suffix)
        except FileNotFoundError:
            pass


def test_windows_protocol_starts_source_program_with_show_flag(protocol, tmp_path, monkeypatch):
    # 用带空格的真实脚本接收 Windows 启动；不直接执行注册表里的命令。
    program = tmp_path / "source with spaces"
    program.mkdir()
    marker = tmp_path / "started.json"
    (program / "run.pyw").write_text(
        "import json, pathlib, sys\n"
        f"pathlib.Path({str(marker)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(notify, "__file__", str(program / "letradar" / "notify.py"))
    notify._register_protocol()
    os.startfile(f"{protocol}://show")
    deadline = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert marker.exists(), "Windows 没有通过通知协议启动程序"
    assert json.loads(marker.read_text(encoding="utf-8")) == ["--show"]


def test_packaged_protocol_uses_installed_exe(protocol, tmp_path, monkeypatch):
    exe = tmp_path / "installed app" / "LetRadar.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(notify, "__file__", str(tmp_path / "temporary extraction" / "letradar" / "notify.py"))
    notify._register_protocol()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{protocol}\shell\open\command") as key:
        command = winreg.QueryValueEx(key, "")[0]
    assert command == subprocess.list2cmdline([str(exe), "--show"])
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{protocol}") as key:
        assert winreg.QueryValueEx(key, "URL Protocol")[0] == ""


def test_toast_launches_program_instead_of_a_webpage(protocol):
    sent = []
    notifier = notify.Notifier.__new__(notify.Notifier)
    notifier.toaster = SimpleNamespace(show_toast=sent.append)
    notifier.fallback = None
    assert notifier.show("VPS 优惠", ["1GB RAM"], attribution="新帖")
    assert sent[0].launch_action == f"{protocol}://show"
    assert sent[0].on_activated is None
