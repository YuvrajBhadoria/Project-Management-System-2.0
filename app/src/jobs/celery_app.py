from celery import Celery

celery_app = Celery(
    "taskflow",
    broker="amqp://guest:guest@localhost:5672//",
    backend="rpc://",
    include=["src.jobs.tasks",
              "src.jobs.workerLifecycle"]
)

celery_app.conf.task_track_started = True

celery_app.conf.beat_schedule = {
    "check-overdue-tasks": {
        "task": "src.jobs.tasks.check_overdue_tasks",
        "schedule": 10.0,
    },
    "check-upcoming-deadlines": {
        "task": "src.jobs.tasks.check_upcoming_deadlines",
        "schedule": 10.0,
    }
}