"""开机自启：用一个测试专用的注册表键，不碰真正的 Run 键。"""
import winreg

import pytest

from letradar import autostart

TEST_KEY = r"Software\LetRadarTest\Run"
NAME = "LetRadarTest"


@pytest.fixture
def key():
    yield TEST_KEY
    for path in (TEST_KEY, r"Software\LetRadarTest"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass


def test_toggle(key):
    assert not autostart.is_enabled(key, NAME)
    autostart.set_enabled(True, key, NAME)
    assert autostart.is_enabled(key, NAME)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        value, _ = winreg.QueryValueEx(k, NAME)
    assert value == autostart.command() and value.endswith("--tray")
    autostart.set_enabled(False, key, NAME)
    assert not autostart.is_enabled(key, NAME)


def test_refresh_fixes_moved_exe(key):
    assert autostart.refresh(key, NAME) is False  # 没开自启就不动
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, r'"C:\old\LetRadar.exe" --tray')
    assert autostart.refresh(key, NAME) is True
    assert autostart.refresh(key, NAME) is False
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        assert winreg.QueryValueEx(k, NAME)[0] == autostart.command()
