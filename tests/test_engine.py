from pathlib import Path

from app.engine import Engine, _looks_like_function, clean_filename, frame_url_matches, strip_js_prefix


def test_strip_js_prefix():
    assert strip_js_prefix("javascript:alert(1)") == "alert(1)"
    assert strip_js_prefix("  JavaScript: void 0; alert(1)") == "alert(1)"
    assert strip_js_prefix("(()=>{})()") == "(()=>{})()"
    assert strip_js_prefix("") == ""


def test_looks_like_function():
    assert _looks_like_function("() => { window.x = 1; }")
    assert _looks_like_function("async () => { await 1; }")
    assert _looks_like_function("(a, b) => a + b")
    assert _looks_like_function("function () { return 1; }")
    assert not _looks_like_function("window.x = 1;")
    assert not _looks_like_function("(()=>{})()")


def test_strip_js_prefix_keeps_arrow_function():
    code = strip_js_prefix("javascript:() => { window._AUTO_RUNNER_DONE = 1; }")
    assert _looks_like_function(code)


def test_clean_filename_removes_windows_forbidden_chars():
    assert clean_filename('거래내역 2026/12:10?.xlsx') == "거래내역 2026_12_10_.xlsx"
    assert clean_filename("") == "download"


def test_frame_url_matches_handles_query_changes():
    assert frame_url_matches("https://bank.example/a/b.jsp?x=1", "https://bank.example/a/b.jsp?x=2")
    assert frame_url_matches("https://bank.example/main", "https://bank.example/main")
    assert not frame_url_matches("https://bank.example/a", "https://other.example/a")


def test_interpret_kakao_result():
    engine = Engine.__new__(Engine)
    verdict = engine._interpret({"kakao": {"status": "warning", "message": "일부 확인"}})
    assert verdict == ("warning", "일부 확인")
    verdict = engine._interpret({"kakao": {"message": "끝"}})
    assert verdict == ("success", "끝")
    assert engine._interpret({}) is None


def test_interpret_ui_state_and_done_flag():
    engine = Engine.__new__(Engine)
    assert engine._interpret({"uiState": "완료", "uiLatest": "백업 완료"}) == ("success", "백업 완료")
    assert engine._interpret({"uiState": "확인 필요", "uiLatest": "2건"}) == ("warning", "2건")
    assert engine._interpret({"autoDone": {"status": "error", "message": "실패"}}) == ("error", "실패")
    assert engine._interpret({"autoDone": True}) == ("success", "완료 신호를 받았습니다.")


def test_needs_login_wait_detects_step(store):
    engine = Engine(store)
    assert engine._needs_login_wait({"waitForLogin": False, "steps": []}) is False
    assert engine._needs_login_wait({"steps": [{"type": "wait_for_login"}]}) is True
    assert engine._needs_login_wait({"waitForLogin": True}) is True


def test_download_dir_defaults_to_task_name(store, tmp_path, monkeypatch):
    engine = Engine(store)
    store.update_settings({"defaultDownloadDir": str(tmp_path / "DL")})
    task = store.add({"name": "은행/거래내역", "startUrl": "https://bank.example"})
    path = engine.download_dir_for(task)
    assert path.exists()
    assert path.name == "은행_거래내역"
    assert str(path).startswith(str(tmp_path / "DL"))


def test_unique_download_path_adds_stamp_and_counter(store, tmp_path):
    engine = Engine(store)
    folder = tmp_path / "out"
    folder.mkdir()
    first = engine._unique_download_path(folder, "거래내역.xlsx")
    assert first.name.endswith("_거래내역.xlsx")
    first.write_bytes(b"x")
    second = engine._unique_download_path(folder, "거래내역.xlsx")
    assert second.name != first.name
    assert "_2" in second.stem


def test_download_path_keeps_extension(store, tmp_path):
    engine = Engine(store)
    target = engine._unique_download_path(tmp_path, "account list.csv")
    assert target.suffix == ".csv"
