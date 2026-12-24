from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends
from src.core.websocketManager import manager
from src.core.dependencies import get_current_websocket_user
import logging
import asyncio
import time

logger = logging.getLogger(__name__)

router = APIRouter()


@router.websocket("/ws/notifications")
async def notification_socket(
    websocket: WebSocket,
    session=Depends(get_current_websocket_user)
):

    current_user, expiration = session

    user_id = current_user[0]

    remaining_time = expiration - time.time()

    if remaining_time <= 0:
        await websocket.close(code=1008)
        return

    try:

        async with asyncio.timeout(remaining_time):

            await manager.connect(user_id, websocket)

            await websocket.send_json({
                "type": "connection_established"
            })

            while True:
                await websocket.receive_text()

    except TimeoutError:

        logger.info(
            "WebSocket session expired for user %s",
            user_id
        )

        manager.disconnect(user_id, websocket)

        try:
            await asyncio.wait_for(
                websocket.close(
                    code=1008,
                    reason="Session expired"
                ),
                timeout=1.0
            )
        except (
            TimeoutError,
            WebSocketDisconnect,
            OSError,
            RuntimeError
        ):
            pass

    except WebSocketDisconnect:
        pass

    finally:
        manager.disconnect(user_id, websocket)
        
        
        
@router.websocket("/ws/test")
async def websocket_test(websocket: WebSocket):
    await websocket.accept()
    
    logger.info("WebSocket Client connected")
    try:
        while True:
            message = await websocket.receive_text()
            logger.info(f"Received: {message}")
            
            await websocket.send_text(f"Server received: {message}")
            
    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
        
    