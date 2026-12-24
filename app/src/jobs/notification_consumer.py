import asyncio
import json
import logging
import os
from dotenv import load_dotenv
load_dotenv()
from uuid import UUID
import aio_pika

from src.core.websocketManager import manager

logger = logging.getLogger(__name__)

RABBITMQ_URL = os.getenv(
    "RABBITMQ_URL",
    "amqp://guest:guest@127.0.0.1:5672/"
)


async def handle_notification(message):

    async with message.process(requeue=False):

        try:
            event = json.loads(message.body)

            if event["event_type"] != "notification.created":
                return

            payload = event["payload"]

            user_id = UUID(payload["user_id"])
            notification_id = UUID(payload["notification_id"])

        except (ValueError, KeyError, TypeError, AttributeError):

            logger.exception("Invalid notification event.")
            return

        await manager.send_personal_message(
            user_id,
            {
                "type": "notification.created",
                "event_id": str(event["event_id"]),
                "notification_id": str(notification_id)
            }
        )
        
async def consume_notifications():

    while True:

        try:
            connection = await aio_pika.connect_robust(
                RABBITMQ_URL,
                timeout=5
            )

            async with connection:

                channel = await connection.channel()

                await channel.set_qos(prefetch_count=10)

                exchange = await channel.declare_exchange(
                    "taskflow.notifications",
                    aio_pika.ExchangeType.FANOUT,
                    durable=True
                )

                queue = await channel.declare_queue(
                    exclusive=True,
                    auto_delete=True,
                    durable=False
                )

                await queue.bind(exchange)

                logger.info("Notification consumer started.")

                async with queue.iterator() as messages:

                    async for message in messages:
                        await handle_notification(message)

        except asyncio.CancelledError:
            logger.info("Notification consumer stopped.")
            raise

        except Exception:
            logger.exception(
                "Notification consumer failed. Reconnecting."
            )

        await asyncio.sleep(5)