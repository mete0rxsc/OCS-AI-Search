"""Run using the bundled interpreter, with no system Python or Qt on PATH."""

import sys
from pathlib import Path

from PyQt6 import QtCore, QtNetwork, QtSvg, QtWidgets


def main() -> None:
    runtime = Path(sys.executable).resolve().parent
    for module in (QtCore, QtWidgets, QtNetwork, QtSvg):
        if not Path(module.__file__).resolve().is_relative_to(runtime):
            raise RuntimeError(f"External Qt module: {module.__file__}")
    app = QtWidgets.QApplication(["runtime-check", "-platform", "offscreen"])
    label = QtWidgets.QLabel("OCS AI Search")
    label.show()
    QtCore.QTimer.singleShot(10, app.quit)
    if app.exec() or label.grab().isNull():
        raise RuntimeError("Qt widget rendering failed")
    print(
        "CPython", sys.version.split()[0], "PyQt6", QtCore.PYQT_VERSION_STR, "Qt", QtCore.qVersion()
    )


if __name__ == "__main__":
    main()
