"""打包：
    python tools/build.py            单文件便携版  →  dist/LetRadar.exe
    python tools/build.py --onedir   文件夹版（安装包用）→  dist/LetRadar/LetRadar.exe
    python tools/build.py --all      两个都打

文件夹版启动时不用先解压到 %TEMP%，安装包（installer/LetRadar.iss）装的就是它。
"""
import argparse
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

COMMON = [
    "--noconfirm", "--clean", "--windowed",
    "--name", "LetRadar",
    "--icon", str(ROOT / "letradar" / "assets" / "icon.ico"),
    "--add-data", f"{ROOT / 'letradar' / 'assets'};letradar/assets",
    "--add-data", f"{ROOT / 'letradar' / 'web'};letradar/web",
    "--add-data", f"{ROOT / 'licenses'};licenses",
    # curl_cffi 的 libcurl 和 cffi 后端（官方 FAQ 的写法）
    "--hidden-import", "_cffi_backend", "--collect-all", "curl_cffi",
    # Windows 通知用到的 WinRT 包
    "--collect-all", "windows_toasts", "--collect-submodules", "winrt",
    # pywebview 的 WebView2 后端（pythonnet）
    "--collect-all", "webview", "--hidden-import", "clr",
    # 内置过盾服务（sarperavci/CloudflareBypassForScraping）：uvicorn 按名字动态加载子模块，DrissionPage / tldextract 带数据文件
    "--collect-submodules", "cf_bypasser", "--collect-submodules", "uvicorn", "--collect-all", "DrissionPage",
    "--collect-all", "tldextract", "--hidden-import", "python_socks",
    "--distpath", str(DIST), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
]


def build(mode: str) -> int:
    args = [sys.executable, "-m", "PyInstaller", f"--{mode}", *COMMON, str(ROOT / "run.pyw")]
    keep = None
    out = DIST / "LetRadar"
    if mode == "onedir" and (out / "data").is_dir():
        # 文件夹版会整个重建 dist/LetRadar；在这里直接运行过的话，里面的 data\ 是数据，先挪开再放回去
        keep = ROOT / "build" / "data-keep"
        shutil.rmtree(keep, ignore_errors=True)
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(out / "data", keep)
    print(" ".join(args), flush=True)
    try:
        return subprocess.call(args, cwd=ROOT)
    finally:
        if keep and keep.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            shutil.move(keep, out / "data")


def main() -> int:
    p = argparse.ArgumentParser(description="打包 LET 优惠雷达")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--onedir", action="store_true", help="只打文件夹版（安装包用）")
    g.add_argument("--all", action="store_true", help="单文件版和文件夹版都打")
    a = p.parse_args()
    modes = ["onedir"] if a.onedir else ["onefile", "onedir"] if a.all else ["onefile"]
    for m in modes:
        rc = build(m)
        if rc:
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
