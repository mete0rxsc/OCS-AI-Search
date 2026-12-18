from __future__ import annotations

import asyncio
import errno
import socket
from dataclasses import replace

import httpx
import uvicorn
from PyQt6.QtCore import QThread, pyqtSignal

from app.core.config import Settings
from app.core.trace import Inspector, TracedClient
from app.gui.ocs import endpoint
from app.main import create_app
from app.services.search import WebSearch


def bind_listener(settings: Settings) -> socket.socket:
    family = socket.AF_INET6 if ":" in settings.host else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_STREAM)
    try:
        try:
            listener.bind((settings.host, settings.port))
        except OSError as exc:
            if exc.errno not in {errno.EADDRINUSE, errno.EACCES, 10048, 10013}:
                raise
            listener.bind((settings.host, 0))
        listener.setblocking(False)
        return listener
    except OSError:
        listener.close()
        raise


class ServiceThread(QThread):
    entry = pyqtSignal(object)
    balance = pyqtSignal(object, object)
    balance_checked = pyqtSignal()
    exa_network_error = pyqtSignal(bool)
    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, settings: Settings):
        super().__init__()
        self.initial = settings
        self.active = settings
        self.server = None
        self.loop = None
        self.running = False

    def run(self):
        try:
            asyncio.run(self.serve())
        except (OSError, SystemExit):
            self.failed.emit("启动失败，请检查监听地址和端口是否被占用")
        except Exception as exc:
            self.failed.emit(f"服务异常退出（{type(exc).__name__}）")
        finally:
            self.running = False
            self.loop = None

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        with bind_listener(self.initial) as listener:
            self.active = replace(self.initial, port=listener.getsockname()[1])
            await self.run_server(listener)

    async def run_server(self, listener):
        self.app = create_app(
            self.active,
            on_entry=self.entry.emit,
            on_balance=lambda result: self.balance.emit(self.app.state.settings, result),
            on_exa_network_error=self.exa_network_error.emit,
        )
        config = uvicorn.Config(
            self.app,
            host=self.active.host,
            port=self.active.port,
            access_log=False,
            log_config=None,
            ws="none",
            timeout_graceful_shutdown=3,
        )
        self.server = uvicorn.Server(config)
        if self.isInterruptionRequested():
            return
        task = asyncio.create_task(self.server.serve(sockets=[listener]))
        while not self.server.started and not task.done():
            await asyncio.sleep(0.03)
        # Uvicorn skips its shutdown path if should_exit is set during startup.
        if self.isInterruptionRequested() and self.server.started:
            self.server.should_exit = True
        if self.server.started and not self.isInterruptionRequested():
            try:
                async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                    response = await client.get(f"http://{endpoint(self.active)}/health")
                    response.raise_for_status()
            except httpx.HTTPError:
                self.server.should_exit = True
                self.failed.emit("本机健康检查失败，请检查监听地址和端口")
            else:
                if not self.isInterruptionRequested() and not task.done():
                    self.running = True
                    self.ready.emit()
        await task

    def configure(self, settings):
        if not self.running or not self.loop:
            return

        async def apply():
            try:
                await self.app.state.configure(
                    replace(settings, host=self.active.host, port=self.active.port)
                )
            except Exception as exc:
                self.failed.emit(f"应用设置失败，请重启服务（{type(exc).__name__}）")

        asyncio.run_coroutine_threadsafe(apply(), self.loop)

    def refresh_balance(self):
        async def refresh():
            try:
                await self.app.state.answer_service.search.check_balance()
            finally:
                self.balance_checked.emit()

        asyncio.run_coroutine_threadsafe(refresh(), self.loop)

    def stop(self):
        self.requestInterruption()
        if self.server and self.server.started:
            self.server.should_exit = True


class BalanceThread(QThread):
    entry = pyqtSignal(object)
    result = pyqtSignal(object, object)

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings

    def run(self):
        asyncio.run(self.check())

    async def check(self):
        trace = Inspector(self.settings, self.entry.emit)
        async with TracedClient(trace, timeout=5) as client:
            result = await WebSearch(self.settings, client, trace).check_balance()
            self.result.emit(self.settings, result)
