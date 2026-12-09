import asyncio
from datetime import datetime, timezone
from typing import Any, cast

from sqlalchemy import delete
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.accounts.models import ActivationToken
from src.core.celery_app import celery_app
from src.core.config import settings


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
    return asyncio.run(_delete_expired_activation_tokens())
