from celery import Celery

from src.core.config import settings

celery_app = Celery(
    "online_cinema",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["src.accounts.tasks"],
)

celery_app.conf.beat_schedule = {
    "cleanup-expired-activation-tokens": {
        "task": "src.accounts.tasks.cleanup_expired_activation_tokens",
        "schedule": 3600.0,
    },
}
