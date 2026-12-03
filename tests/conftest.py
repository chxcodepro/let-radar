"""测试的临时文件放进项目里的 .tmp\\tests（不写 C 盘的 %TEMP%），数据目录默认指到临时目录，不碰真实数据。"""
import os
import pathlib
import tempfile

_TMP = pathlib.Path(__file__).resolve().parent.parent / ".tmp" / "tests"
_TMP.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(_TMP)
os.environ.setdefault("LETRADAR_HOME", tempfile.mkdtemp(prefix="letradar-test-"))
