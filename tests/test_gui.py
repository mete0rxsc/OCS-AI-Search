import json
import socket
import sqlite3
from contextlib import closing
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QPlainTextEdit, QSystemTrayIcon

from app.core.config import PROJECT_ROOT, Settings, read_env, save_env
from app.core.trace import Entry
from app.gui.cache_preview import CachePreview
from app.gui.ocs import configuration
from app.gui.window import Console
from app.services.cache import QuestionCache
from app.services.search import Balance


@pytest.fixture(scope="module")
def qt():
    app = QApplication.instance() or QApplication(["gui-tests", "-platform", "offscreen"])
    app.setStyle("Fusion")
    return app


def test_background_and_glass_settings_persist_with_white_fallback(qt, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    window = Console(path, autostart=False)
    assert window.wall.isNull() and qt.property("liquid_glass")
    window.prefs.fields["LIQUID_GLASS"].click()
    window.prefs.fields["BACKGROUND_ENABLED"].click()
    assert not window.wall.isNull()
    picture = tmp_path / "自定义 #1.png"
    image = QImage(40, 20, QImage.Format.Format_RGB32)
    image.fill(0x3484AA)
    assert image.save(str(picture))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(picture), ""))
    window.prefs.pick_image.click()
    assert window.wall.width() == 40
    window.close()
    other = Console(path, autostart=False)
    assert other.wall.width() == 40 and not qt.property("liquid_glass")
    other.prefs.fields["BACKGROUND_ENABLED"].click()
    assert other.wall.isNull() and other.prefs.flush().background_path == str(picture)
    picture.unlink()
    other.prefs.fields["BACKGROUND_ENABLED"].click()
    assert other.wall.isNull() and "读取失败" in other.prefs.image_name.text()
    other.prefs.reset_image.click()
    assert not other.wall.isNull() and read_env(path)["BACKGROUND_PATH"] == ""
    other.close()


def test_copy_static_and_ipv6_template(qt, tmp_path):
    window = Console(tmp_path / ".env", autostart=False)
    window.copy_button.click()
    expected = json.loads((PROJECT_ROOT / "ocs-config.json").read_text(encoding="utf-8"))
    assert json.loads(qt.clipboard().text()) == expected
    assert window.saving.text() == "已复制到剪贴板"
    ipv6 = json.loads(configuration(Settings(host="::1", port=8200)))
    assert ipv6[0]["url"] == "http://[::1]:8200/query"
    window.close()


def wait_until(predicate):
    for _ in range(250):
        if predicate():
            return
        QTest.qWait(20)
    pytest.fail("GUI worker timed out")


def test_close_and_tray_exit_release_gateway(qt, tmp_path, monkeypatch):
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda: True)
    path = tmp_path / ".env"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    save_env({"PORT": str(port)}, path)
    for via_tray in (False, True):
        window = Console(path)
        window.enable_tray()
        window.show()
        try:
            wait_until(lambda: window.worker and window.worker.running)
            assert window.worker.active.port == port
            assert window.tray.isVisible()
            if via_tray:
                window.tray.contextMenu().actions()[-1].trigger()
            else:
                window.close()
            wait_until(lambda: window.worker is None and window.isHidden())
            assert not window.tray.isVisible()
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        finally:
            if window.port_notice:
                window.port_notice.copy_button.click()
            window.closing = True
            window.close()
            wait_until(lambda: window.worker is None)


def test_conflict_requires_verified_copy_and_persists_port(qt, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        old = occupied.getsockname()[1]
        save_env({"PORT": str(old)}, path)
        window = Console(path)
        window.show()
        try:
            wait_until(lambda: window.port_notice is not None)
            notice = window.port_notice
            actual = window.worker.active.port
            assert actual != old and int(read_env(path)["PORT"]) == actual
            assert window.address.text() == f"127.0.0.1:{actual}"
            assert window.prefs.fields["PORT"].text() == str(actual)
            with httpx.Client(trust_env=False) as client:
                assert client.get(f"http://127.0.0.1:{actual}/health").json()["status"] == "ok"
            QTest.keyClick(notice, Qt.Key.Key_Escape)
            QTest.keyClick(notice, Qt.Key.Key_F4, Qt.KeyboardModifier.AltModifier)
            notice.close()
            assert notice.isVisible() and qt.activeModalWidget() is notice
            with monkeypatch.context() as patch:
                patch.setattr("app.gui.ocs.copy_configuration", lambda _: "剪贴板写入失败")
                notice.copy_button.click()
                assert notice.isVisible() and notice.error.isVisible()
            notice.copy_button.click()
            assert window.port_notice is None
            config = json.loads(qt.clipboard().text())[0]
            assert config["url"] == f"http://127.0.0.1:{actual}/query"
            assert config["homepage"] == f"http://127.0.0.1:{actual}/health"
            window.copy_button.click()
            assert json.loads(qt.clipboard().text())[0] == config
        finally:
            if window.port_notice:
                window.port_notice.copy_button.click()
            window.close()
            wait_until(lambda: window.worker is None)
    restarted = Console(path, autostart=False)
    assert restarted.prefs.flush().port == actual
    restarted.close()


def test_save_debounce_and_balance_alert_turn_search_off(qt, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    save_env({"SEARCH_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": uuid4().hex}, path)
    window = Console(path, autostart=False)
    monkeypatch.setattr(window.prefs, "confirm_cost", lambda: False)
    window.prefs.fields["SEARCH_ENABLED"].click()
    assert not window.prefs.fields["SEARCH_ENABLED"].isChecked()
    monkeypatch.setattr(window.prefs, "confirm_cost", lambda: True)
    window.prefs.fields["SEARCH_ENABLED"].click()
    QTest.qWait(700)
    assert read_env(path)["SEARCH_ENABLED"] == "true"
    settings = window.prefs.flush()
    low = Balance("¥0.09", "请充值", low=True)
    window.balance(replace(settings, deepseek_api_key=uuid4().hex), low)
    window.balance(replace(settings, deepseek_balance_threshold=1), low)
    assert window.prefs.fields["SEARCH_ENABLED"].isChecked()
    window.balance(settings, low)
    assert not window.prefs.fields["SEARCH_ENABLED"].isChecked()
    assert "充值" in window.warning.text() and "已停止" in window.warning.text()
    assert not window.recharge.isHidden()
    opened = []
    monkeypatch.setattr(
        "app.gui.preferences.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    window.recharge.click()
    assert opened == ["https://platform.deepseek.com/top_up"]
    assert read_env(path)["SEARCH_ENABLED"] == "false"
    window.close()


def test_detail_tracks_response_pause_filter_and_clear(qt, tmp_path):
    window = Console(tmp_path / ".env", autostart=False)
    window.prefs.fields["REDUCE_MOTION"].click()
    window.show()
    qt.processEvents()
    logs = window.logs
    entry = Entry("本地服务", "POST", "/query", "question")
    logs.receive(entry)
    logs.expand(logs.rows[entry.id])
    logs.toggle()
    logs.receive(entry.finish("失败", "reply", 200))
    assert "等待返回" in logs.details.response.toPlainText()
    logs.toggle()
    assert "reply" in logs.details.response.toPlainText()
    assert "question" in logs.details.request.toPlainText()
    assert "失败" in logs.rows[entry.id].text(5)
    logs.filter_bar.select(1)
    assert logs.rows[entry.id].isHidden()
    logs.filter_bar.select(2)
    assert not logs.rows[entry.id].isHidden()
    logs.clear()
    assert not logs.entries and logs.open_id is None
    window.close()


def test_exa_warning_follows_connection_and_provider(qt, tmp_path, monkeypatch):
    window = Console(tmp_path / ".env", autostart=False)
    prefs = window.prefs
    prefs.fields["SEARCH_ENABLED"].click()
    assert prefs.exa_warning.isHidden()
    prefs.set_exa_warning(True)
    assert not prefs.exa_warning.isHidden()
    prefs.set_exa_warning(False)
    assert prefs.exa_warning.isHidden()
    prefs.set_exa_warning(True)
    monkeypatch.setattr(prefs, "confirm_cost", lambda: True)
    prefs.provider.setCurrentIndex(prefs.provider.findData("deepseek"))
    assert prefs.exa_warning.isHidden()
    window.close()


def test_status_cell_has_the_same_selection_background_as_its_neighbors(qt, tmp_path):
    window = Console(tmp_path / ".env", autostart=False)
    window.show()
    entry = Entry("本地服务", "GET", "/health").finish("成功", "ok", 200)
    logs = window.logs
    logs.receive(entry)
    tree = logs.tree
    tree.setCurrentItem(logs.rows[entry.id])
    qt.processEvents()
    screenshot = tree.viewport().grab().toImage()
    ratio = screenshot.devicePixelRatio()
    y = int((tree.visualItemRect(logs.rows[entry.id]).top() + 5) * ratio)
    colors = [
        screenshot.pixelColor(int((tree.columnViewportPosition(i) + 5) * ratio), y)
        for i in (4, 5, 6)
    ]
    assert colors[0] == colors[1] == colors[2]
    assert colors[1].blue() > colors[1].red()
    window.close()


def test_cache_preview_navigation_and_details(qt, tmp_path, monkeypatch):
    path = tmp_path / "sample.sqlite3"
    monkeypatch.setattr("app.gui.preferences.CACHE_PATH", path)
    window = Console(tmp_path / ".env", autostart=False)
    window.prefs.preview.click()
    preview = window.findChild(CachePreview)
    assert preview.body.currentWidget() is preview.message and not path.exists()
    path.write_bytes(b"damaged database")
    preview.refresh.click()
    assert "无法读取" in preview.message.text()
    path.unlink()
    QuestionCache(path, 20).initialize()
    title = "长题干" * 100
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            "INSERT INTO answers (id, answer, accessed, title) VALUES (?, 'A', ?, ?)",
            [(str(i), i, title) for i in range(11)],
        )
    preview.refresh.click()
    assert preview.table.topLevelItemCount() == 10 and not preview.previous.isEnabled()
    preview.next.click()
    assert preview.table.topLevelItemCount() == 1 and not preview.next.isEnabled()
    assert preview.table.topLevelItem(0).text(0) == "11"
    preview.previous.click()
    preview.table.itemClicked.emit(preview.table.topLevelItem(0), 1)
    question, editor = preview.findChildren(QPlainTextEdit)
    assert question.toPlainText().splitlines()[0] == title
    assert "缺少选项" in question.toPlainText()
    editor.setPlainText("B")
    from app.gui.glass import Button

    next(b for b in preview.findChildren(Button) if b.text() == "保存答案").click()
    assert preview.page.records[0].answer == "B"
    preview.close()
    window.close()
