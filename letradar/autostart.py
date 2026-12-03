"""开机自启：写当前用户的 Run 注册表项（HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run）。"""
from __future__ import annotations

import pathlib
import sys
import winreg

from .paths import APP_NAME, frozen

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> str:
    """开机时执行的命令：带 --tray，直接缩在托盘里。"""
    if frozen():
        return f'"{sys.executable}" --tray'
    exe = pathlib.Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    script = pathlib.Path(__file__).resolve().parent.parent / "run.pyw"
    return f'"{pyw if pyw.exists() else exe}" "{script}" --tray'


def is_enabled(key_path: str = RUN_KEY, name: str = APP_NAME) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            value, _ = winreg.QueryValueEx(k, name)
            return bool(value)
    except FileNotFoundError:
        return False


def refresh(key_path: str = RUN_KEY, name: str = APP_NAME) -> bool:
    """已开自启但 exe 挪了位置：把注册表里的命令改成现在的路径。返回是否改过。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            value, _ = winreg.QueryValueEx(k, name)
    except FileNotFoundError:
        return False
    if value and value != command():
        set_enabled(True, key_path, name)
        return True
    return False


def set_enabled(on: bool, key_path: str = RUN_KEY, name: str = APP_NAME) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
