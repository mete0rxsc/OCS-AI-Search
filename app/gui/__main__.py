import platform
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from app.core.config import ENV_FILE
from app.gui.instance import DesktopInstance
from app.gui.setup import initialize_settings
from app.gui.updates import Updater
from app.gui.window import Console


def initialize_platform():
    # CPython 3.11 shells out to cmd /c ver on the first platform.system() call.
    # Populate the cached result before Uvicorn starts its worker thread.
    if sys.platform == "win32" and hasattr(platform, "_syscmd_ver"):
        original = platform._syscmd_ver
        try:
            platform._syscmd_ver = lambda: (
                "Windows",
                "",
                ".".join(map(str, sys.getwindowsversion().platform_version)),
            )
            platform.uname()
        finally:
            platform._syscmd_ver = original


def main():
    initialize_platform()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    instance = DesktopInstance()
    if not instance.acquire():
        return
    if not initialize_settings(ENV_FILE):
        instance.release()
        return
    window = Console()
    instance.attach(window)
    window.enable_tray()
    updater = Updater(window)
    if updater.just_updated:
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    window.show()
    try:
        return_code = app.exec()
    finally:
        updater.stop()
        # Qt can leave the event loop without delivering a window close event.
        if window.worker:
            window.worker.stop()
            window.worker.wait()
        if window.lookup:
            window.lookup.wait()
        instance.release()
    sys.exit(return_code)


if __name__ == "__main__":
    main()
