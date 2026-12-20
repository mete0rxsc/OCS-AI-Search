import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit

from app.core.config import Settings, read_env, save_env
from app.gui.setup import SetupDialog, initialize_settings
from app.gui.window import Console


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication(["setup-tests", "-platform", "offscreen"])


def test_cancel_and_existing_settings(qt, tmp_path):
    path = tmp_path / ".env"
    QTimer.singleShot(0, lambda: qt.activeModalWidget().reject())
    assert not initialize_settings(path)
    assert not path.exists()
    save_env({"PORT": "8081"}, path)
    assert initialize_settings(path)
    assert read_env(path) == {"PORT": "8081"}


@pytest.mark.parametrize("search,cache", [(True, False), (False, True)])
def test_setup_round_trip(qt, tmp_path, monkeypatch, search, cache):
    path = tmp_path / ".env"
    wizard = SetupDialog(path)
    wizard.show()
    wizard.next.click()
    assert wizard.pages.currentIndex() == 0 and wizard.error.text()
    assert wizard.fields["AI_API_KEY"].echoMode() == QLineEdit.EchoMode.Password
    wizard.fields["AI_API_KEY"].setText("demo")
    wizard.fields["AI_MODEL"].setText("test-model")
    wizard.fields["AI_BASE_URL"].setText("invalid")
    wizard.next.click()
    assert wizard.pages.currentIndex() == 0 and wizard.error.text()
    wizard.fields["AI_BASE_URL"].setText("https://example.org/v1")
    wizard.next.click()
    assert not wizard.search.isChecked()
    wizard.search.setChecked(search)
    wizard.next.click()
    assert not wizard.cache.isChecked()
    wizard.cache.setChecked(cache)
    wizard.back.click()
    assert wizard.search.isChecked() == search
    wizard.next.click()
    assert wizard.cache.isChecked() == cache and not path.exists()
    with monkeypatch.context() as patch:
        def deny_write(*args):
            raise PermissionError

        patch.setattr("app.gui.setup.save_env", deny_write)
        wizard.next.click()
        assert wizard.pages.currentIndex() == 2 and wizard.error.text() and not path.exists()
    wizard.next.click()
    assert wizard.pages.currentIndex() == 3 and wizard.next.text() == "完成"
    wizard.fireworks.animation.setCurrentTime(750)
    assert not wizard.fireworks.grab().isNull()
    wizard.next.click()
    assert wizard.result() == QDialog.DialogCode.Accepted
    assert initialize_settings(path)
    saved = Settings.from_values(read_env(path))
    assert saved.ai_base_url == "https://example.org/v1"
    assert saved.ai_api_key == "demo" and saved.ai_model == "test-model"
    assert saved.search_enabled == search and saved.cache_enabled == cache


def test_protocol_preview_and_persistence(qt, tmp_path):
    path = tmp_path / ".env"
    wizard = SetupDialog(path)
    wizard.fields["AI_BASE_URL"].setText("http://localhost:11434/api/chat")
    wizard.fields["AI_MODEL"].setText("local")
    assert "Ollama" in wizard.preview_url.text()
    for _ in range(4):
        wizard.next.click()
    assert wizard.result() == QDialog.DialogCode.Accepted
    assert read_env(path)["AI_PROTOCOL"] == "auto"
    window = Console(path, autostart=False)
    prefs = window.prefs
    assert "Ollama" in prefs.preview_url.text()
    prefs.protocol.setCurrentIndex(prefs.protocol.findData("responses"))
    assert prefs.preview_url.text().endswith("/responses")
    assert prefs.flush().ai_protocol == "responses"
    assert read_env(path)["AI_PROTOCOL"] == "responses"
    window.close()


def test_modal_scrim_tracks_window(qt, tmp_path):
    window = Console(tmp_path / ".env", autostart=False)
    window.show()
    dialog = QDialog(window)
    dialog.open()
    window.resize(900, 600)
    qt.processEvents()
    assert window.scrim.isVisible() and window.scrim.geometry() == window.rect()
    dialog.reject()
    qt.processEvents()
    assert window.scrim.isHidden()
    window.close()
