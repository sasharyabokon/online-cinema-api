import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, cast

from sqlalchemy import delete
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.accounts.models import ActivationToken
from src.core.celery_app import celery_app
from src.core.config import settings

logger = logging.getLogger(__name__)


async def _delete_expired_activation_tokens() -> int:
    engine = create_async_engine(settings.DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            assert isinstance(session, AsyncSession)
            now = datetime.now(timezone.utc)
            stmt = delete(ActivationToken).where(ActivationToken.expires_at <= now)
            result = cast(CursorResult[Any], await session.execute(stmt))
            await session.commit()
            return int(result.rowcount or 0)
    finally:
        await engine.dispose()


@celery_app.task(name="src.accounts.tasks.cleanup_expired_activation_tokens")
def cleanup_expired_activation_tokens() -> int:
    deleted = asyncio.run(_delete_expired_activation_tokens())
    logger.info("Deleted %s expired activation tokens", deleted)
    return deleted


@celery_app.task(name="src.accounts.tasks.send_order_payment_email")
def send_order_payment_email(
    recipient_email: str,
    order_id: int,
    amount: str,
) -> dict[str, str]:
    logger.info(
        "Sending payment confirmation email to %s for order #%s (amount: %s)",
        recipient_email,
        order_id,
        amount,
    )
    return {
        "recipient": recipient_email,
        "order_id": str(order_id),
        "status": "sent",
    }
