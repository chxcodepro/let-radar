"""程序名、数据目录、资源文件的位置。

数据（设置、数据库、日志、窗口缓存、临时文件）放在程序所在目录的 data\\ 里：
装在 D 盘就全在 D 盘，不往 C 盘的 %APPDATA% 写。程序目录写不进去（比如装在 Program Files）才退回 %APPDATA%\\LetRadar。
以前的版本放在 %APPDATA%\\LetRadar，新版第一次启动时自动搬过来（见 migrate_legacy）。
"""
from __future__ import annotations

import os
import pathlib
import shutil
import sys

APP_NAME = "LetRadar"
DISPLAY_NAME = "LET 优惠雷达"
AUMID = "LetRadar.App"  # Windows 通知用的应用 ID
LET_BASE = "https://lowendtalk.com"

_cached: pathlib.Path | None = None


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def program_dir() -> pathlib.Path:
    """打包后是 exe 所在目录；源码运行是项目根目录。"""
    if frozen():
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parent.parent


def legacy_dir() -> pathlib.Path:
    """以前版本的数据目录（测试时用 LETRADAR_LEGACY_HOME 换个地方）。"""
    return pathlib.Path(os.environ.get("LETRADAR_LEGACY_HOME")
                        or os.path.join(os.environ.get("APPDATA") or str(pathlib.Path.home()), APP_NAME))


def _writable(d: pathlib.Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def data_dir() -> pathlib.Path:
    """数据目录：LETRADAR_HOME（测试用）> 程序目录\\data > %APPDATA%\\LetRadar。"""
    global _cached
    env = os.environ.get("LETRADAR_HOME")
    if env:
        p = pathlib.Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    if _cached is None:
        cand = program_dir() / "data"
        _cached = cand if _writable(cand) else legacy_dir()
        _cached.mkdir(parents=True, exist_ok=True)
    return _cached


def tmp_dir() -> pathlib.Path:
    p = data_dir() / "tmp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def migrate_legacy() -> list[str]:
    """新数据目录还是空的、旧目录里有数据：把设置、数据库、窗口缓存复制过来（旧目录原样保留）。返回复制了哪些。"""
    if os.environ.get("LETRADAR_HOME") and not os.environ.get("LETRADAR_LEGACY_HOME"):
        return []  # 测试用的临时数据目录，别把真实数据复制进去
    dst, src = data_dir(), legacy_dir()
    if dst.resolve() == src.resolve() or not src.is_dir():
        return []
    if (dst / "config.json").exists() or (dst / "state.db").exists():
        return []
    copied = []
    for name in ("config.json", "state.db", "state.db-wal", "state.db-shm"):
        if (src / name).is_file():
            shutil.copy2(src / name, dst / name)
            copied.append(name)
    if (src / "webview").is_dir():  # 窗口的本地存储（筛选条件等）
        shutil.copytree(src / "webview", dst / "webview", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*Cache*", "GPUCache", "Code Cache", "Crashpad"))
        copied.append("webview")
    return copied


def asset(name: str) -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "assets" / name
