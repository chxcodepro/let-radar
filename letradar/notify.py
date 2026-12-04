"""Windows 系统通知：点通知唤起程序主窗口。"""
from __future__ import annotations

import logging
import pathlib
import shutil

from .paths import AUMID, DISPLAY_NAME, asset, data_dir, frozen

log = logging.getLogger(__name__)


def _stable_icon() -> pathlib.Path | None:
    """单文件 exe 每次运行都解压到新的临时目录，注册表里要放一个不会消失的图标路径。"""
    src = pathlib.Path(asset("icon.ico"))
    if not src.exists():
        return None
    if not frozen():
        return src
    dst = data_dir() / "icon.ico"
    try:
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copyfile(src, dst)
        return dst
    except OSError:
        return src


class Notifier:
    def __init__(self, on_click, fallback=None) -> None:
        """on_click()：点击通知时唤起窗口；fallback(title, body)：备用托盘气泡。"""
        self.on_click = on_click
        self.fallback = fallback
        self.toaster = None
        try:
            from windows_toasts import InteractableWindowsToaster
            from windows_toasts.register_hkey_aumid import register_hkey

            icon = _stable_icon()
            # 在当前用户下登记应用名和图标，通知上显示「LET 优惠雷达」而不是 Python
            register_hkey(AUMID, DISPLAY_NAME, icon)
            self.toaster = InteractableWindowsToaster(DISPLAY_NAME, AUMID)
        except Exception as e:
            log.warning("Windows 通知初始化失败，改用托盘气泡：%s", e)

    def show(self, title: str, lines: list[str], *, attribution: str | None = None) -> bool:
        lines = [x for x in lines if x][:2]
        if self.toaster is not None:
            try:
                from windows_toasts import Toast

                toast = Toast([title[:120], *[x[:200] for x in lines]], attribution_text=attribution,
                              on_activated=lambda _: self.on_click())
                self.toaster.show_toast(toast)
                return True
            except Exception as e:
                log.warning("发通知失败：%s", e)
        if self.fallback:
            try:
                self.fallback(title, "\n".join(lines))
                return True
            except Exception as e:
                log.warning("托盘气泡也失败：%s", e)
        return False
