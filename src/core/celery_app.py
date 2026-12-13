from celery import Celery
from celery.schedules import crontab

from src.core.config import settings

celery_app = Celery(
    "online_cinema",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["src.accounts.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    beat_schedule={
        "cleanup-expired-activation-tokens-every-hour": {
            "task": "src.accounts.tasks.cleanup_expired_activation_tokens",
            "schedule": crontab(minute=0),
        },
    },
)
