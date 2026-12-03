"""设置：存成 %APPDATA%\\LetRadar\\config.json，设置窗口里改。"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading

from .paths import data_dir

log = logging.getLogger(__name__)

# AI 判断出来的方案类型（推送哪些在设置里勾）
TYPES = ["VPS", "NAT VPS", "存储 VPS", "VDS", "独立服务器", "虚拟主机", "其他"]

DEFAULTS: dict = {
    # OpenAI 兼容接口（DeepSeek、硅基流动、OpenRouter、OpenAI 等），在设置窗口里填
    "ai_base_url": "",
    "ai_api_key": "",
    "ai_model": "",
    "push_types": ["VPS", "NAT VPS", "存储 VPS", "VDS"],
    "watch_replies": True,  # 楼主在自己优惠帖里的新回复（加方案、补货）
    "watch_megathread": True,  # Megathread 里商家和管理员发的闪购
    "mega_pattern": r"mega\s*-?\s*thread",
    "interval_sec": 90,
    "max_age_hours": 24,  # 比这更早发的不推送（电脑关机很久后再开，不补推旧帖）
    # 库存核实：AI 判断是优惠后打开下单链接看有没有货；售罄的不推，推过的 24 小时内复查，补货了再推
    "stock_check": True,
    "stock_recheck": True,
    # 过盾服务（sarperavci/CloudflareBypassForScraping），可选；被 Cloudflare 拦住的下单页交给它
    # 过盾服务（sarperavci/CloudflareBypassForScraping）已经内置：程序启动时在后台起一个，用本机的 Chrome / Edge 无窗口运行
    "cf_bypass_builtin": True,
    # 想用别处跑的过盾服务时填它的地址（和口令）；填了就不用内置的
    "cf_bypass_url": "",
    "cf_bypass_token": "",
    "autostart": False,
    "start_minimized": True,
}


class Config:
    def __init__(self, path=None) -> None:
        self.path = path or (data_dir() / "config.json")
        self._lock = threading.Lock()
        self._data = copy.deepcopy(DEFAULTS)
        self._migrated = False
        self.load()
        if self._migrated:
            self.save()  # 旧字段从文件里去掉

    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                self._data.update({k: v for k, v in saved.items() if k in DEFAULTS})
                if saved.get("cf_bypass_dir"):
                    # 上一版「本机服务目录」配套写的地址：现在过盾服务内置了，清掉它才会用内置的
                    if str(saved.get("cf_bypass_url") or "").rstrip("/") == "http://127.0.0.1:18191":
                        self._data["cf_bypass_url"] = ""
                    self._migrated = True
        except FileNotFoundError:
            pass
        except Exception as e:  # 文件坏了就用默认值，不让程序起不来
            log.warning("配置文件读不了，用默认设置：%s", e)

    def save(self) -> None:
        with self._lock:
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def get(self, key: str, default=None):
        with self._lock:
            return copy.deepcopy(self._data.get(key, DEFAULTS.get(key, default)))

    def update(self, values: dict) -> None:
        with self._lock:
            self._data.update({k: v for k, v in values.items() if k in DEFAULTS})
        self.save()

    def ai_ready(self) -> bool:
        return all(str(self.get(k) or "").strip() for k in ("ai_base_url", "ai_api_key", "ai_model"))
