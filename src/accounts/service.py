from datetime import datetime, timedelta, timezone
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.accounts.models import (
    ActivationToken,
    PasswordResetToken,
    RefreshToken,
    User,
    UserGroup,
    UserGroupEnum,
    UserProfile,
)
from src.accounts.schemas import UserProfileUpdateRequest, UserRegisterRequest
from src.accounts.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


async def get_or_create_group(db: AsyncSession, group_name: UserGroupEnum) -> UserGroup:
    result = await db.execute(select(UserGroup).where(UserGroup.name == group_name))
    group = result.scalar_one_or_none()
    if group is None:
        group = UserGroup(name=group_name)
        db.add(group)
        await db.flush()
    return group


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(
        select(User)
        .options(selectinload(User.group), selectinload(User.profile))
        .where(User.email == email.lower())
    )
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    result = await db.execute(
        select(User)
        .options(selectinload(User.group), selectinload(User.profile))
        .where(User.id == user_id)
    )
    return result.scalar_one_or_none()


async def register_user(db: AsyncSession, data: UserRegisterRequest) -> User:
    normalized_email = data.email.lower()
    existing = await get_user_by_email(db, normalized_email)
    if existing is not None:
        raise ValueError("User with this email already exists")

    user_group = await get_or_create_group(db, UserGroupEnum.USER)
    user = User(
        email=normalized_email,
        hashed_password=hash_password(data.password),
        is_active=False,
        group_id=user_group.id,
    )
    db.add(user)
    await db.flush()

    profile = UserProfile(user_id=user.id)
    activation = ActivationToken(
        user_id=user.id,
        token=secrets.token_urlsafe(32),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db.add_all([profile, activation])
    await db.commit()

    created_user = await get_user_by_id(db, user.id)
    assert created_user is not None
    return created_user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User | None:
    user = await get_user_by_email(db, email)
    if user is None:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


async def issue_token_pair(db: AsyncSession, user: User) -> tuple[str, str]:
    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)

    db_refresh = RefreshToken(
        user_id=user.id,
        token=refresh_token,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(db_refresh)
    await db.commit()
    return access_token, refresh_token


async def refresh_tokens(
    db: AsyncSession, refresh_token_str: str
) -> tuple[str, str] | None:
    payload = decode_token(refresh_token_str)
    if payload is None or payload.get("type") != "refresh":
        return None

    sub = payload.get("sub")
    if sub is None:
        return None

    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token == refresh_token_str)
    )
    stored_token = result.scalar_one_or_none()
    if stored_token is None:
        return None

    if stored_token.expires_at <= datetime.now(timezone.utc):
        await db.delete(stored_token)
        await db.commit()
        return None

    user = await get_user_by_id(db, int(sub))
    if user is None or not user.is_active:
        return None

    await db.delete(stored_token)
    await db.flush()
    return await issue_token_pair(db, user)


async def update_user_profile(
    db: AsyncSession, user: User, data: UserProfileUpdateRequest
) -> User:
    if user.profile is None:
        user.profile = UserProfile(user_id=user.id)
        db.add(user.profile)

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(user.profile, field, value)

    await db.commit()
    updated = await get_user_by_id(db, user.id)
    assert updated is not None
    return updated


async def create_password_reset_token(db: AsyncSession, user: User) -> str:
    existing = await db.execute(
        select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
    )
    old_token = existing.scalar_one_or_none()
    if old_token is not None:
        await db.delete(old_token)
        await db.flush()

    token_str = secrets.token_urlsafe(32)
    reset_token = PasswordResetToken(
        user_id=user.id,
        token=token_str,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add(reset_token)
    await db.commit()
    return token_str
