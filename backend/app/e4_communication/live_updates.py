"""Best-effort process-local calendar change notifications."""

import asyncio
import logging
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect


_LOGGER = logging.getLogger(__name__)


class CalendarPublishError(RuntimeError):
    """Raised when a calendar update could not be sent to a subscriber."""


class CalendarBroadcaster:
    def __init__(self) -> None:
        self._clients: dict[str, set[WebSocket]] = defaultdict(set)
        self._mutex = asyncio.Lock()

    async def connect(self, court_id: UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._mutex:
            self._clients[str(court_id)].add(websocket)

    async def disconnect(self, court_id: UUID, websocket: WebSocket) -> None:
        async with self._mutex:
            clients = self._clients.get(str(court_id))
            if clients is None:
                return
            clients.discard(websocket)
            if not clients:
                self._clients.pop(str(court_id), None)

    async def publish(self, court_id: str, event_id: str | None = None) -> None:
        async with self._mutex:
            clients = tuple(self._clients.get(court_id, ()))
        stale: list[WebSocket] = []
        failures = 0
        for websocket in clients:
            try:
                message = {"type": "calendar.changed", "court_id": court_id}
                if event_id is not None:
                    message["event_id"] = event_id
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError, OSError):
                stale.append(websocket)
                failures += 1
        for websocket in stale:
            async with self._mutex:
                self._clients.get(court_id, set()).discard(websocket)
        if stale:
            _LOGGER.info("Removed %d disconnected calendar subscribers", len(stale))
        if failures:
            raise CalendarPublishError("One or more calendar subscribers could not be notified.")


async def calendar_websocket(websocket: WebSocket, court_id: UUID) -> None:
    settings = websocket.app.state.settings
    if websocket.headers.get("origin") != settings.frontend_origin:
        await websocket.close(code=1008)
        return
    broadcaster: CalendarBroadcaster = websocket.app.state.calendar_updates
    await broadcaster.connect(court_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await broadcaster.disconnect(court_id, websocket)
