from src.data.database import pool
from celery.signals import worker_process_init, worker_process_shutdown
import logging
logger = logging.getLogger(__name__)

@worker_process_init.connect
def intialize_worker(**kwargs):
    # Open a new database connection for the worker process
    pool.open(wait=False)
    logger.info("Worker process initialized. Database connection opened.")

@worker_process_shutdown.connect
def shutdown_worker(**kwargs):
    # Close the database connection for the worker process
    pool.close()
    logger.info("Worker process shutting down. Database connection closed.")
