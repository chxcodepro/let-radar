"""内置过盾服务：把 sarperavci/CloudflareBypassForScraping（MIT 许可，3.0）跑在本程序的一个后台线程里。

- 程序启动时在后台起一个只听 127.0.0.1 的小服务（空闲端口），库存核实被 Cloudflare 拦住时找它。
- 浏览器用本机已装的 Brave / Chrome / Edge（Windows 10/11 自带 Edge），无窗口运行，用它自己的临时配置目录
  （名字以 cfb-brave- 开头），不碰你平时用的浏览器。
- 正常退出时关掉它开的浏览器；上次程序崩溃留下的（父进程已经没了的 cfb-brave- 无头浏览器）下次启动时清掉。
"""
from __future__ import annotations

import logging
import os
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

PROFILE_MARK = "cfb-brave-"  # 过盾服务给自己浏览器建的临时配置目录前缀


def find_browser() -> str | None:
    """过盾服务要一个 Chromium 内核的浏览器：Brave（作者推荐）> Chrome > Edge。"""
    pf, pf86, local = os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")
    cands = [
        rf"{pf}\BraveSoftware\Brave-Browser\Application\brave.exe", rf"{pf86}\BraveSoftware\Brave-Browser\Application\brave.exe",
        rf"{local}\BraveSoftware\Brave-Browser\Application\brave.exe",
        rf"{pf}\Google\Chrome\Application\chrome.exe", rf"{pf86}\Google\Chrome\Application\chrome.exe",
        rf"{local}\Google\Chrome\Application\chrome.exe",
        rf"{pf86}\Microsoft\Edge\Application\msedge.exe", rf"{pf}\Microsoft\Edge\Application\msedge.exe",
    ]
    return next((c for c in cands if c and Path(c).is_file()), None)


def cleanup_orphans() -> int:
    """结束上次崩溃留下的过盾浏览器：命令行带 cfb-brave- 配置目录、无头、而且启动它的进程已经不在了。
    别人（比如单独跑的过盾服务）开的同类浏览器父进程还活着，不动。返回结束了几个。"""
    try:
        import psutil
    except ImportError:
        return 0
    killed = 0
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if PROFILE_MARK not in cmd or "--headless" not in cmd or "--type=" in cmd:
                continue  # 只看浏览器主进程（子进程带 --type=，主进程结束它们也会跟着退出）
            if psutil.pid_exists(p.info["ppid"]):
                continue
            for c in p.children(recursive=True):
                c.kill()
            p.kill()
            killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if killed:
        log.info("清掉了上次留下的 %d 个过盾浏览器", killed)
    return killed


def cleanup_profiles() -> int:
    """删掉崩溃后留下的 cfb-brave- 临时配置目录。只在临时目录是本程序自己的（数据目录\\tmp）时才清，
    系统的 %TEMP% 里可能有别人（单独跑的过盾服务）正在用的，不碰。返回删了几个。"""
    from .paths import data_dir

    tmp = Path(tempfile.gettempdir()).resolve()
    if not tmp.is_relative_to(data_dir().resolve()):
        return 0
    n = 0
    for d in tmp.glob(PROFILE_MARK + "*"):
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
            n += not d.exists()
    return n


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BuiltinBypass:
    def __init__(self) -> None:
        self.server = None
        self.thread: threading.Thread | None = None
        self.port: int | None = None
        self.state = ""  # 给设置窗口看的一句话
        self.lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}" if self.running() else ""

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and self.server and self.server.started)

    def start(self) -> str:
        with self.lock:
            if self.running():
                return self.state
            try:
                self.state = self._start()
            except Exception as e:
                log.exception("内置过盾服务启动失败")
                self.state = f"启动失败：{type(e).__name__}: {e}"
            log.info("内置过盾服务：%s", self.state)
            return self.state

    def _start(self) -> str:
        browser = find_browser()
        if not browser:
            return "没找到 Brave / Chrome / Edge，用不了"
        cleanup_orphans()
        cleanup_profiles()
        # 这些设置在导入时读取，必须先设好
        os.environ.update(CF_BROWSER_PATH=browser, CF_HEADLESS="true", CF_BROWSERS="1", CF_CACHE_ENABLED="false")
        import uvicorn
        from cf_bypasser.server.app import create_app

        self.port = _free_port()
        config = uvicorn.Config(create_app(), host="127.0.0.1", port=self.port, log_config=None, log_level="warning",
                                access_log=False, lifespan="on")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True, name="cf-bypass")
        self.thread.start()
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and self.thread.is_alive() and not self.server.started:
            time.sleep(0.2)
        if not self.server.started:
            return "启动超时，看日志"
        return f"运行中（{Path(browser).stem}，无窗口）"

    def stop(self, timeout: float = 20) -> None:
        """正常退出：让服务走完关闭流程（关掉它开的浏览器）。"""
        with self.lock:
            if self.server and self.thread and self.thread.is_alive():
                self.server.should_exit = True
                self.thread.join(timeout)
            self.server, self.thread, self.port, self.state = None, None, None, ""

    def restart(self) -> str:
        self.stop()
        return self.start()
