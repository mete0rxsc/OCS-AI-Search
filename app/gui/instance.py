import os
from hashlib import sha256
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMessageBox


class DesktopInstance(QObject):
    """Own the desktop lock until the gateway and background threads have stopped."""

    def __init__(self):
        super().__init__()
        directory = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "OCS-AI-Search"
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = QLockFile(str(directory / "desktop.lock"))
        self.lock.setStaleLockTime(0)
        self.prefix = "ocs-desktop-" + sha256(str(directory).encode()).hexdigest()[:16]
        self.server = QLocalServer()
        self.window = None
        self.server.newConnection.connect(self.receive)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def acquire(self):
        if not self.lock.tryLock(0):
            valid, pid, _, _ = self.lock.getLockInfo()
            if not valid:
                QMessageBox.warning(None, "OCS AI Search", "无法获取运行状态，请稍后重试。")
                return False
            prompt = QMessageBox()
            prompt.setWindowTitle("OCS AI Search 已在运行")
            prompt.setText("关闭原窗口并重新启动 OCS AI Search？")
            prompt.setInformativeText("确定后将停止原网关，等待端口释放后再启动。")
            confirm = prompt.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
            cancel = prompt.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(cancel)
            prompt.exec()
            replace = prompt.clickedButton() is confirm
            client = QLocalSocket()
            client.connectToServer(f"{self.prefix}-{pid}")
            if client.waitForConnected(1500):
                client.write(b"quit" if replace else b"show")
                client.waitForBytesWritten(1000)
                client.disconnectFromServer()
            if not replace:
                return False
            if not self.lock.tryLock(15000):
                QMessageBox.warning(None, "OCS AI Search", "原程序仍在运行，请先处理原窗口的提示，再重新启动。")
                return False
        if not self.server.listen(f"{self.prefix}-{os.getpid()}"):
            self.lock.unlock()
            QMessageBox.warning(None, "OCS AI Search", self.server.errorString())
            return False
        return True

    def attach(self, window):
        self.window = window
        self.receive()

    def receive(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            client.disconnected.connect(client.deleteLater)
            client.readyRead.connect(self.command)
            if client.bytesAvailable() >= 4:
                self.handle(client)

    def command(self):
        self.handle(self.sender())

    def handle(self, client):
        if client.bytesAvailable() < 4:
            return
        command = bytes(client.read(4))
        client.disconnectFromServer()
        if self.window is None:
            # Setup runs before the main window and still owns the single-instance lock.
            dialog = QApplication.activeModalWidget()
            if dialog and command == b"quit":
                dialog.close()
            elif dialog and command == b"show":
                dialog.showNormal()
                dialog.raise_()
                dialog.activateWindow()
            return
        if self.window.closing:
            return
        if command == b"show":
            self.window.restore_window()
        elif command == b"quit":
            if self.window.port_notice or not self.window.prefs.flush():
                self.window.restore_window()
                return
            self.window.close()

    def release(self):
        self.server.close()
        self.lock.unlock()
