"""程序入口：只开一个实例、托盘、网页窗口（pywebview / WebView2）、后台监控线程。"""
from __future__ import annotations

import argparse
import collections
import ctypes
import hashlib
import logging
import os
import socket
import sys
import tempfile
import threading
from logging.handlers import RotatingFileHandler

import webview

from . import __version__, autostart
from .ai import Analyzer
from .config import Config
from .fetch import LetClient
from .notify import Notifier
from .paths import APP_NAME, AUMID, DISPLAY_NAME, data_dir, migrate_legacy, tmp_dir
from .bypass_builtin import BuiltinBypass
from .stock import StockChecker
from .store import Store
from .tray import Tray
from .watcher import Watcher
from .webapi import Api

log = logging.getLogger("letradar")

# 单实例按数据目录区分：平时只有一个；用 LETRADAR_HOME 指到别的目录（测试）时互不影响
#（LETRADAR_INSTANCE 也能直接指定，用来在你开着的那份旁边试跑打包好的程序）
_INST = os.environ.get("LETRADAR_INSTANCE") or (
    APP_NAME + ("." + hashlib.md5(str(data_dir()).lower().encode()).hexdigest()[:8] if os.environ.get("LETRADAR_HOME") else ""))
MUTEX_NAME = f"Local\\{_INST}.Instance"
SHOW_EVENT = f"Local\\{_INST}.Show"
WEB_DIR = __import__("pathlib").Path(__file__).resolve().parent / "web"


class _Lines(logging.Handler):
    def __init__(self, buf: collections.deque) -> None:
        super().__init__()
        self.buf = buf

    def emit(self, record) -> None:
        try:
            self.buf.append(self.format(record))
        except Exception:
            pass


def setup_logging(buf: collections.deque) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(data_dir() / "letradar.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    mh = _Lines(buf)
    mh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(mh)
    # 写日志出错（比如控制台是 GBK、消息里有 £）只能丢掉这一条，绝不能把异常抛回业务代码
    logging.raiseExceptions = False
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        try:
            sys.stderr.reconfigure(errors="backslashreplace")
        except Exception:
            pass
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    for noisy in ("PIL", "urllib3", "asyncio", "pywebview"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def pick_port() -> int:
    """给窗口的本地网页服务挑端口。pywebview 默认固定用 42001：别的 pywebview 程序（或另一份本程序）
    先占了它，我们的窗口就会打开人家的页面。这里按实例名算一个固定起点（端口不变，筛选条件等本地存储才留得住），
    被占了就往后找空的。"""
    start = 43000 + int(hashlib.md5(_INST.encode()).hexdigest(), 16) % 2000
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:  # 都被占了：让系统给一个空端口（传 0 会退回 42001）
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SingleInstance:
    """Windows 命名互斥量：已经在运行就通知那个实例把窗口弹出来，自己退出。"""

    def __init__(self) -> None:
        k32 = ctypes.windll.kernel32
        self.k32 = k32
        self.mutex = k32.CreateMutexW(None, False, MUTEX_NAME)
        self.already = k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
        self.event = k32.CreateEventW(None, False, False, SHOW_EVENT)

    def signal_existing(self) -> None:
        self.k32.SetEvent(self.event)

    def wait_for_show(self, on_show) -> None:
        def loop():
            while True:
                if self.k32.WaitForSingleObject(self.event, 0xFFFFFFFF) == 0:
                    on_show()

        threading.Thread(target=loop, daemon=True, name="show-signal").start()


class App:
    def __init__(self, args) -> None:
        self.log_lines: collections.deque = collections.deque(maxlen=400)
        setup_logging(self.log_lines)
        log.info("%s %s 启动，数据目录：%s", DISPLAY_NAME, __version__, data_dir())
        try:
            moved = migrate_legacy()
            if moved:
                log.info("已把旧版数据（%s）复制到新的数据目录；旧目录没动，确认无误后可以自己删掉", "、".join(moved))
        except Exception:
            log.exception("复制旧版数据失败，这次从空白设置开始")
        self.version = 0  # 记录有变化就加 1，网页据此决定要不要重新拉列表
        self.cfg = Config()
        self.store = Store()
        self.client = LetClient()
        self.analyzer = Analyzer(self.cfg)
        self.tray = Tray(self.command, lambda: self.watcher.paused)
        self.notifier = Notifier(fallback=self.tray.notify)
        self.bypass = BuiltinBypass()
        self.stock = StockChecker(self.cfg, on_slow_result=lambda key, ev: self.watcher.apply_stock(key, ev))
        self.stock.builtin = self.bypass
        self.watcher = Watcher(self.cfg, self.store, self.client, self.analyzer, self.notifier, emit=self._emit, stock=self.stock)
        self.api = Api(self)
        self.quitting = False
        # 试跑的副本（指定了 LETRADAR_HOME / LETRADAR_INSTANCE）不能把开机自启改成指向自己
        if not (os.environ.get("LETRADAR_HOME") or os.environ.get("LETRADAR_INSTANCE")):
            try:
                if autostart.refresh():
                    log.info("程序换了位置，已更新开机自启的路径")
            except OSError:
                log.exception("检查开机自启失败")
        show = args.show or not self.cfg.ai_ready() or not (args.tray or self.cfg.get("start_minimized"))
        self.window = webview.create_window(
            DISPLAY_NAME, url=str(WEB_DIR / "index.html"), js_api=self.api, width=1280, height=820, min_size=(900, 600),
            hidden=not show, background_color="#FAF8F3", text_select=True,
            focus=not os.environ.get("LETRADAR_NO_FOCUS"),  # 测试截图时别抢用户的焦点
        )
        self.window.events.closing += self._on_closing
        self._tooltip = ""

    # ---------- 托盘菜单、单实例信号都走这里（任意线程）
    def command(self, cmd: str) -> None:
        if cmd == "show":
            self.show_window()
        elif cmd == "check":
            self.watcher.check_now()
        elif cmd == "toggle_pause":
            self.api.toggle_pause()
        elif cmd == "quit":
            self.quit()

    def _emit(self, kind: str, *args) -> None:
        if kind in ("found", "analyzed", "baseline", "status"):
            self.bump()
        if kind == "status":
            self._update_tooltip()

    def bump(self) -> None:
        self.version += 1

    def _update_tooltip(self) -> None:
        st = self.watcher.status
        state = {"checking": "正在检查", "error": "出错了，会自动重试"}.get(st["state"], "监控中")
        if st.get("quota_retry_at") and self.cfg.ai_ready():
            state = "AI 额度不足，等待恢复"
        text = f"{DISPLAY_NAME} · " + ("已暂停" if self.watcher.paused else state)
        if text != self._tooltip:
            self._tooltip = text
            self.tray.set_tooltip(text)

    def refresh_tray(self) -> None:
        self.tray.refresh_menu()
        self._update_tooltip()

    # ---------- 窗口
    def show_window(self) -> None:
        try:
            self.window.restore()
            self.window.show()
        except Exception:
            log.exception("打开窗口失败")

    def hide_window(self) -> None:
        self.window.hide()
        if not self.store.meta("hide_tip_shown"):
            self.store.set_meta("hide_tip_shown", 1)
            self.notifier.show("LET 优惠雷达还在后台运行", ["关窗口只是缩到右下角托盘；要退出请右键托盘图标选「退出」"])

    def _on_closing(self):
        if self.quitting:
            return True
        threading.Thread(target=self.hide_window, daemon=True).start()
        return False  # 拦下关闭，只是藏到托盘

    def quit(self) -> None:
        log.info("退出")
        self.quitting = True
        self.watcher.stop()
        self.bypass.stop()
        self.tray.stop()
        try:
            self.window.destroy()
        except Exception:
            pass

    def start_bypass(self) -> None:
        """按设置开 / 关内置过盾服务：开着「内置」、又没填外部地址时才开。"""
        try:
            want = bool(self.cfg.get("cf_bypass_builtin", True)) and not str(self.cfg.get("cf_bypass_url") or "").strip()
            if want:
                self.bypass.start()
            else:
                self.bypass.stop()
        except Exception:
            log.exception("开关内置过盾服务出错")  # 窗口程序没有控制台，线程里的异常不记日志就看不到
        self.bump()

    def run(self, inst: SingleInstance) -> None:
        self.tray.start()
        self.watcher.start()
        threading.Thread(target=self.start_bypass, daemon=True, name="cf-bypass-start").start()
        inst.wait_for_show(lambda: self.command("show"))
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(data_dir() / "webview"), http_port=pick_port())


def use_private_temp() -> None:
    """临时文件（过盾浏览器的临时配置目录等）放进 数据目录\\tmp，不落到 C 盘的 %TEMP%。
    之后启动的子进程（浏览器、WebView2）也继承这个 TEMP。"""
    try:
        t = str(tmp_dir())
    except OSError:
        return
    os.environ["TEMP"] = os.environ["TMP"] = t
    tempfile.tempdir = t


def main() -> None:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument("--tray", action="store_true", help="启动后只缩在托盘里（开机自启用）")
    parser.add_argument("--show", action="store_true", help="显示主窗口（点击系统通知时使用）")
    args, _ = parser.parse_known_args()

    inst = SingleInstance()
    if inst.already:
        inst.signal_existing()
        return
    use_private_temp()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(AUMID)
    except Exception:
        pass
    App(args).run(inst)
