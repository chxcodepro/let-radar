"""右下角托盘图标和菜单。"""
from __future__ import annotations

import logging
import threading

import pystray
from PIL import Image

from .paths import APP_NAME, DISPLAY_NAME, asset

log = logging.getLogger(__name__)


class Tray:
    def __init__(self, post, is_paused) -> None:
        """post(cmd)：把命令交给主窗口线程处理；is_paused()：菜单上「暂停监控」打不打勾。"""
        menu = pystray.Menu(
            pystray.MenuItem("打开 LET 优惠雷达", lambda icon, item: post("show"), default=True),
            pystray.MenuItem("立即检查", lambda icon, item: post("check")),
            pystray.MenuItem("暂停监控", lambda icon, item: post("toggle_pause"), checked=lambda item: is_paused()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda icon, item: post("quit")),
        )
        self.icon = pystray.Icon(APP_NAME, Image.open(asset("icon.png")), DISPLAY_NAME, menu)

    def start(self) -> None:
        threading.Thread(target=self.icon.run, daemon=True, name="tray").start()

    def notify(self, title: str, body: str) -> None:
        """备用通知：托盘气泡。"""
        self.icon.notify(body or " ", title)

    def set_tooltip(self, text: str) -> None:
        try:
            self.icon.title = text[:120]
        except Exception:
            pass

    def refresh_menu(self) -> None:
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            pass
