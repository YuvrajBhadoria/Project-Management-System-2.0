import logging
import time
from kombu import Producer, Exchange
from src.data.database import pool
from src.data import outboxData
from src.jobs.celery_app import celery_app

logger = logging.getLogger(__name__)

POLL_INTERVAL = 1
MAX_BACKOFF = 300

EVENT_TASK_MAP = {"report.requested": "src.jobs.tasks.generate_project_report"}

notification_exchange = Exchange("taskflow.notifications", type="fanout", durable=True)


def publish_notification_event(event):

    message = {
        "event_id": str(event["id"]),
        "event_type": event["event_type"],
        "payload": event["payload"],
    }

    with celery_app.connection_for_write() as connection:

        producer = Producer(connection)

        producer.publish(
            message,
            exchange=notification_exchange,
            routing_key="",
            serializer="json",
            declare=[notification_exchange],
            retry=False,
            mandatory=False,
            timeout=5,
            confirm_timeout=5,
        )

    logger.info("Notification event %s published successfully.", event["id"])

def publish_event(event):

    if event["event_type"] == "notification.created":
        publish_notification_event(event)
        return

    task_name = EVENT_TASK_MAP.get(event["event_type"])

    if task_name is None:
        raise ValueError(f"Unknown event type: {event['event_type']}")

    returned_messages = []

    def on_return(exception, exchange, routing_key, message):
        returned_messages.append(exception)

    with celery_app.connection_for_write(connect_timeout=5) as connection:

        connection.ensure_connection(max_retries=0)

        producer = Producer(connection, on_return=on_return)

        celery_app.send_task(
            task_name,
            kwargs=event["payload"],
            task_id=str(event["id"]),
            producer=producer,
            retry=False,
            mandatory=True,
            delivery_mode=2,
            timeout=5,
            confirm_timeout=5,
            ignore_result=True,
        )
        
        if returned_messages:
            raise RuntimeError("Message could not be routed to a queue")


def process_next_event():

    with pool.connection() as conn:

        with conn.transaction():

            event = outboxData.getNextEvent(conn)

            if event is None:
                return False

            event_id = event["id"]

            logger.info(f"Processing outbox event {event_id}")

            try:
                publish_event(event)

            except Exception as e:

                delay = min(5 * (2 ** min(event["attempts"], 6)), MAX_BACKOFF)

                outboxData.scheduleEventRetry(conn, event_id, delay, type(e).__name__)

                logger.exception(
                    f"Failed to publish event {event_id}. "
                    f"Retrying in {delay} seconds."
                )

            else:
                outboxData.markPublished(conn, event_id)

        logger.info(f"Outbox event {event_id} processed.")

    return True


def run_publisher():

    pool.open(wait=True)

    logger.info("Outbox publisher started.")

    try:
        while True:

            try:
                processed = process_next_event()

                if not processed:
                    time.sleep(POLL_INTERVAL)

            except Exception:
                logger.exception("Outbox publisher encountered an error.")
                time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        logger.info("Stopping outbox publisher.")

    finally:
        pool.close()
        logger.info("Outbox publisher stopped.")


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
    )

    run_publisher()

