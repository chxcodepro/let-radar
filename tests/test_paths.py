"""数据目录放在程序目录的 data\\，写不进去才退回 %APPDATA%；旧版数据第一次启动时复制过来。"""
import sys
import tempfile

import pytest

from letradar import app, bypass_builtin, paths


@pytest.fixture
def frozen_exe(tmp_path, monkeypatch):
    """假装是打包后的 exe，装在 tmp_path\\prog 里；旧版数据目录指到 tmp_path\\old。"""
    prog = tmp_path / "prog"
    prog.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(prog / "LetRadar.exe"))
    monkeypatch.delenv("LETRADAR_HOME", raising=False)
    monkeypatch.setenv("LETRADAR_LEGACY_HOME", str(tmp_path / "old"))
    monkeypatch.setattr(paths, "_cached", None)
    return prog


def test_data_in_program_dir(frozen_exe):
    assert paths.data_dir() == frozen_exe / "data"
    assert (frozen_exe / "data").is_dir()
    assert paths.tmp_dir() == frozen_exe / "data" / "tmp"


def test_falls_back_when_program_dir_not_writable(frozen_exe, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "_writable", lambda d: False)
    assert paths.data_dir() == tmp_path / "old"


def test_migrate_copies_old_data_once(frozen_exe, tmp_path):
    old = tmp_path / "old"
    (old / "webview" / "EBWebView" / "Default" / "Local Storage").mkdir(parents=True)
    (old / "webview" / "EBWebView" / "Default" / "Cache").mkdir()
    (old / "webview" / "EBWebView" / "Default" / "Cache" / "big.bin").write_bytes(b"x" * 10)
    (old / "webview" / "EBWebView" / "Default" / "Local Storage" / "ls.ldb").write_text("filters")
    (old / "config.json").write_text('{"ai_model": "m"}', encoding="utf-8")
    (old / "state.db").write_bytes(b"db")
    (old / "letradar.log").write_text("log")

    moved = paths.migrate_legacy()
    new = frozen_exe / "data"
    assert moved == ["config.json", "state.db", "webview"]
    assert (new / "config.json").read_text(encoding="utf-8") == '{"ai_model": "m"}'
    assert (new / "webview" / "EBWebView" / "Default" / "Local Storage" / "ls.ldb").read_text() == "filters"
    assert not (new / "webview" / "EBWebView" / "Default" / "Cache").exists()  # 缓存不搬
    assert not (new / "letradar.log").exists()
    assert (old / "config.json").exists()  # 旧目录原样保留

    # 新目录已经有数据：不再覆盖
    (old / "config.json").write_text('{"ai_model": "changed"}', encoding="utf-8")
    assert paths.migrate_legacy() == []
    assert (new / "config.json").read_text(encoding="utf-8") == '{"ai_model": "m"}'


def test_migrate_skipped_for_test_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LETRADAR_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LETRADAR_LEGACY_HOME", raising=False)
    assert paths.migrate_legacy() == []


def test_private_temp(frozen_exe, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)
    for k in ("TEMP", "TMP"):
        monkeypatch.setenv(k, "C:\\Windows\\Temp")
    app.use_private_temp()
    tmp = frozen_exe / "data" / "tmp"
    assert tempfile.gettempdir() == str(tmp)
    assert tempfile.mkdtemp(prefix="cfb-brave-").startswith(str(tmp))
    import os
    assert os.environ["TEMP"] == os.environ["TMP"] == str(tmp)
    # 崩溃留下的过盾临时配置目录，下次启动清掉
    assert bypass_builtin.cleanup_profiles() == 1
    assert not list(tmp.glob("cfb-brave-*"))


def test_cleanup_profiles_leaves_system_temp_alone(frozen_exe, tmp_path, monkeypatch):
    other = tmp_path / "systemp"
    (other / "cfb-brave-abc").mkdir(parents=True)
    monkeypatch.setattr(tempfile, "tempdir", str(other))
    assert bypass_builtin.cleanup_profiles() == 0
    assert (other / "cfb-brave-abc").exists()
