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
        "schedule": 3600.0,
    },
    "check-upcoming-deadlines": {
        "task": "src.jobs.tasks.check_upcoming_deadlines",
        "schedule": 3600.0,
    },
    "recover-abandoned-reports": {
        "task": "src.jobs.tasks.recover_abandoned_reports",
        "schedule": 60.0,
    },
}

celery_app.conf.broker_transport_options = {
    **celery_app.conf.broker_transport_options,
    "confirm_publish": True
}