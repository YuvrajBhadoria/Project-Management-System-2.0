from fastapi import FastAPI
import os
from contextlib import asynccontextmanager
from src.cacheX.pool import ConnectionPool
from src.data.database import pool
from src.routes import (
    userRoutes,
    organizationRoutes,
    projectRoutes,
    TeamRoutes,
    taskRoutes,
    commentRoutes,
    activityRoutes,
    reportRoutes,
    notificationRoute,
    webSocketRoutes,
)
from src.core.nullCache import NullCache
from src.routes import activityRoutes
from contextlib import suppress
from src.jobs.notification_consumer import consume_notifications
import asyncio
from src.core.rateLimiter import rate_limit_middleware

import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)

    try:
        cache_enabled = os.getenv("CACHE_ENABLED", "false").lower() == "true"
        if cache_enabled:
            app.state.cache = ConnectionPool(
                host=os.getenv("CACHEX_HOST", "127.0.0.1"),
                port=int(os.getenv("CACHEX_PORT", "1234")),
                max_connections=int(os.getenv("CACHEX_POOL_SIZE", "10")),
                timeout=float(os.getenv("CACHEX_SOCKET_TIMEOUT", "0.5")),
                wait_timeout=float(os.getenv("CACHEX_POOL_TIMEOUT", "1.0")),
            )
            print("Cache is enabled. Using ConnectionPool.")
        else:
            app.state.cache = NullCache()

            print("Cache is disabled. Using NullCache.")
        try:
            consumer_task = asyncio.create_task(consume_notifications())
            try:
                logger.info("Starting RabbitMQ notification consumer")
                yield

            finally:
                consumer_task.cancel()

                with suppress(asyncio.CancelledError):
                    await consumer_task
                    
        finally:
            app.state.cache.close()

    finally:
        pool.close()


app = FastAPI(lifespan=lifespan)

app.middleware("http")(rate_limit_middleware)

app.include_router(userRoutes.router)
app.include_router(organizationRoutes.router)
app.include_router(TeamRoutes.router)
app.include_router(projectRoutes.router)
app.include_router(taskRoutes.router)
app.include_router(commentRoutes.router)
app.include_router(activityRoutes.router)
app.include_router(reportRoutes.router)
app.include_router(notificationRoute.router)
app.include_router(webSocketRoutes.router)
