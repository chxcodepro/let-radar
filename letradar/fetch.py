"""访问 LowEndTalk：模拟 Chrome 的 TLS 指纹，串行限速，被拦截时自动退避。"""
from __future__ import annotations

import logging
import random
import threading
import time

from curl_cffi import requests

from .paths import LET_BASE

log = logging.getLogger(__name__)


class Blocked(Exception):
    """被 Cloudflare 拦截或限流（403 / 429 / 503），过一会儿自动重试。"""


class Unreachable(Exception):
    """LowEndTalk 暂时连不上：超时、连接被断、Cloudflare 回源失败（HTTP 5xx）。重试过了，下一轮再试。"""


TRANSIENT_HTTP = {500, 502, 504, 520, 521, 522, 523, 524, 525, 526, 527}
_CURL_TEXT = {6: "域名解析失败", 7: "连不上服务器", 28: "连接超时", 35: "SSL 握手被断开", 52: "服务器没有返回内容", 55: "发送数据失败", 56: "接收数据失败"}


def _net_reason(e: Exception) -> str:
    code = getattr(e, "code", None)
    return _CURL_TEXT.get(code, f"{type(e).__name__}") if code else type(e).__name__


class NeedLogin(Exception):
    """页面要登录才能看。"""


class NotFound(RuntimeError):
    """HTTP 404：帖子被删 / 移走，或者这一页不存在（评论被删过，按评论数算出的最后一页会多出来）。"""


class LetClient:
    def __init__(self, min_interval: float = 1.5, timeout: int = 30) -> None:
        self.min_interval = min_interval
        self.timeout = timeout
        self._session = None
        self._lock = threading.Lock()
        self._last = 0.0
        self._backoff_until = 0.0
        self._step = 0
        self.requests = 0
        self.retry_delays = (3.0, 8.0)  # 临时错误重试前等多久（测试里改成 0）

    def _sess(self):
        if self._session is None:
            self._session = requests.Session(impersonate="chrome")
        return self._session

    def get(self, path: str) -> str:
        url = path if path.startswith("http") else LET_BASE + path
        with self._lock:
            now = time.monotonic()
            if now < self._backoff_until:
                raise Blocked(f"之前被限流，{int(self._backoff_until - now)} 秒后再试")
            wait = self._last + self.min_interval - now
            if wait > 0:
                time.sleep(wait + random.uniform(0, 0.3))
            r, why = None, ""
            for attempt in range(len(self.retry_delays) + 1):
                if attempt:
                    time.sleep(self.retry_delays[attempt - 1])
                self._last = time.monotonic()
                self.requests += 1
                try:
                    r = self._sess().get(url, timeout=self.timeout, allow_redirects=True)
                except Exception as e:
                    self._session = None  # 连接出问题换个新会话
                    r, why = None, _net_reason(e)
                    continue
                if r.status_code in TRANSIENT_HTTP:
                    why = f"HTTP {r.status_code}" + ("，Cloudflare 连不上论坛服务器" if r.status_code >= 520 else "")
                    continue
                break
            if r is None or r.status_code in TRANSIENT_HTTP:
                raise Unreachable(f"{why}，重试 {len(self.retry_delays)} 次都没成功")
        if r.status_code in (403, 429, 503):
            self._step = min(self._step + 1, 6)
            self._backoff_until = time.monotonic() + 30 * 2 ** (self._step - 1)
            raise Blocked(f"HTTP {r.status_code}")
        if "/entry/signin" in str(r.url):
            raise NeedLogin(url)
        if r.status_code == 404:
            raise NotFound(f"HTTP 404：{url}")
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}：{url}")
        self._step = 0
        return r.text
