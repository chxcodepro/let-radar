"""程序名、数据目录、资源文件的位置。"""
from __future__ import annotations

import os
import pathlib
import sys

APP_NAME = "LetRadar"
DISPLAY_NAME = "LET 优惠雷达"
AUMID = "LetRadar.App"  # Windows 通知用的应用 ID
LET_BASE = "https://lowendtalk.com"


def data_dir() -> pathlib.Path:
    """配置、数据库、日志放在 %APPDATA%\\LetRadar（测试时用 LETRADAR_HOME 换个地方）。"""
    base = os.environ.get("LETRADAR_HOME") or os.path.join(os.environ.get("APPDATA") or str(pathlib.Path.home()), APP_NAME)
    p = pathlib.Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def asset(name: str) -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "assets" / name


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
