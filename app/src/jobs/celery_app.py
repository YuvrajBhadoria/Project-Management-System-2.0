from celery import Celery

celery_app = Celery(
    "taskflow",
    broker="amqp://guest:guest@localhost:5672//",
    backend="rpc://",
    include=["src.jobs.tasks",
              "src.jobs.workerLifecycle"]
)

celery_app.conf.task_track_started = True