"""打包成单个 exe：python tools/build.py  →  dist/LetRadar.exe"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

args = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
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
    "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
    str(ROOT / "run.pyw"),
]
print(" ".join(args))
sys.exit(subprocess.call(args, cwd=ROOT))
