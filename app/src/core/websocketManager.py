from fastapi import WebSocket, WebSocketDisconnect
from fastapi import WebSocket, WebSocketDisconnect
from uuid import UUID
import logging
import asyncio

logger = logging.getLogger(__name__)


class ConnectionManager:

    def __init__(self):
        self.active_connection: dict[UUID, set[WebSocket]] = {}

    async def connect(self, user_id: UUID, websocket: WebSocket):
        try:
            await websocket.accept()
            self.active_connection.setdefault(user_id, set()).add(websocket)
        except Exception as e:
            raise RuntimeError("Couldn't connect websocket")

    def disconnect(self, user_id: UUID, websocket: WebSocket):

        websockets = self.active_connection.get(user_id)
        if websockets is None:
            return

        websockets.discard(websocket)

        if not websockets:
            self.active_connection.pop(user_id, None)

        logger.info(f"Connection removed for user {user_id}.")

    async def send_personal_message(self, user_id: UUID, message: dict):

        websockets = self.active_connection.get(user_id)

        if not websockets:
            return

        results = await asyncio.gather(
            *[
                self._safe_send(user_id, websocket, message)
                for websocket in list(websockets)
            ]
        )

        successful = sum(results)
        failed = len(results) - successful

        logger.info("User %s: delivered=%d, failed=%d", user_id, successful, failed)

    def is_online(self, user_id: UUID) -> bool:
        return bool(self.active_connection.get(user_id))

    def get_connection_count(self) -> int:
        try:
            connected_user_count = sum(
                len(sockets) for sockets in self.active_connection.values()
            )
            return connected_user_count
        except Exception as e:
            logger.error(f"Unable to get socket connection count: e")
            return 0

    async def _safe_send(
        self, user_id: UUID, websocket: WebSocket, message: dict
    ) -> bool:

        try:
            await asyncio.wait_for(websocket.send_json(message), timeout=2.0)

            return True

        except (TimeoutError, WebSocketDisconnect, OSError, RuntimeError) as e:

            logger.warning("WebSocket send failed for user %s: %s", user_id, e)

            self.disconnect(user_id, websocket)

            try:
                await asyncio.wait_for(websocket.close(code=1011), timeout=1.0)
            except (TimeoutError, WebSocketDisconnect, OSError, RuntimeError):
                pass

            return False


manager = ConnectionManager()
