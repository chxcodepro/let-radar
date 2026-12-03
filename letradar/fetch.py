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


class NeedLogin(Exception):
    """页面要登录才能看。"""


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
            self._last = time.monotonic()
            self.requests += 1
            try:
                r = self._sess().get(url, timeout=self.timeout, allow_redirects=True)
            except Exception:
                self._session = None  # 连接出问题换个新会话
                raise
        if r.status_code in (403, 429, 503):
            self._step = min(self._step + 1, 6)
            self._backoff_until = time.monotonic() + 30 * 2 ** (self._step - 1)
            raise Blocked(f"HTTP {r.status_code}")
        if "/entry/signin" in str(r.url):
            raise NeedLogin(url)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}：{url}")
        self._step = 0
        return r.text
