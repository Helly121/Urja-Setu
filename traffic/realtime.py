from __future__ import annotations

import asyncio
import threading
from typing import Any

from fastapi import WebSocket


class TrafficMetricsHub:
    """Session-scoped metrics WebSockets; annotated video uses a separate HTTP stream."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: dict[str, list[tuple[WebSocket, asyncio.AbstractEventLoop]]] = {}

    def register(
        self,
        session_id: str,
        websocket: WebSocket,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        with self._lock:
            self._clients.setdefault(session_id, []).append((websocket, loop))

    def unregister(self, session_id: str, websocket: WebSocket) -> None:
        with self._lock:
            clients = self._clients.get(session_id, [])
            remaining = [(client, loop) for client, loop in clients if client is not websocket]
            if remaining:
                self._clients[session_id] = remaining
            else:
                self._clients.pop(session_id, None)

    def broadcast(self, session_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            clients = list(self._clients.get(session_id, []))
        for websocket, loop in clients:
            try:
                future = asyncio.run_coroutine_threadsafe(websocket.send_json(event), loop)
                future.add_done_callback(self._observe_send_failure)
            except RuntimeError:
                self.unregister(session_id, websocket)

    def _observe_send_failure(self, future: Any) -> None:
        if future.cancelled():
            return
        future.exception()
