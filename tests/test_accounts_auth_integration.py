from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import (
    ActivationToken,
    PasswordResetToken,
    RefreshToken,
    UserGroupEnum,
)
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


async def test_register_activate_login_refresh_logout(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    email = "moviegoer@example.com"
    password = "StrongPassword123"

    register_resp = await client.post(
        "/api/v1/accounts/register",
        json={"email": email, "password": password},
    )
    assert register_resp.status_code == 201
    user_data = register_resp.json()
    assert user_data["email"] == email
    assert user_data["is_active"] is False
    assert user_data["group"]["name"] == UserGroupEnum.USER.value

    duplicate_resp = await client.post(
        "/api/v1/accounts/register",
        json={"email": email, "password": password},
    )
    assert duplicate_resp.status_code == 400

    inactive_login = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": password},
    )
    assert inactive_login.status_code == 403

    token_row = (
        await db_session.execute(
            select(ActivationToken).where(ActivationToken.user_id == user_data["id"])
        )
    ).scalar_one()
    assert _as_utc(token_row.expires_at) > datetime.now(timezone.utc)

    activate_resp = await client.post(
        "/api/v1/accounts/activate",
        json={"token": token_row.token},
    )
    assert activate_resp.status_code == 200
    assert activate_resp.json()["is_active"] is True

    login_resp = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]
    assert tokens["token_type"] == "bearer"

    me_resp = await client.get(
        "/api/v1/accounts/me",
        headers=_auth_headers(access_token),
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == email

    refresh_resp = await client.post(
        "/api/v1/accounts/refresh",
        json={"refresh_token": refresh_token},
    )
    assert refresh_resp.status_code == 200
    new_tokens = refresh_resp.json()
    assert new_tokens["access_token"]
    assert new_tokens["refresh_token"]
    assert new_tokens["refresh_token"] != refresh_token

    logout_resp = await client.post(
        "/api/v1/accounts/logout",
        json={"refresh_token": new_tokens["refresh_token"]},
    )
    assert logout_resp.status_code == 200

    stored_refresh = (
        await db_session.execute(
            select(RefreshToken).where(
                RefreshToken.token == new_tokens["refresh_token"]
            )
        )
    ).scalar_one_or_none()
    assert stored_refresh is None

    reuse_after_logout = await client.post(
        "/api/v1/accounts/refresh",
        json={"refresh_token": new_tokens["refresh_token"]},
    )
    assert reuse_after_logout.status_code == 401


async def test_expired_activation_and_resend(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    email = "expired@example.com"
    password = "StrongPassword123"

    register_resp = await client.post(
        "/api/v1/accounts/register",
        json={"email": email, "password": password},
    )
    assert register_resp.status_code == 201
    user_id = register_resp.json()["id"]

    token_row = (
        await db_session.execute(
            select(ActivationToken).where(ActivationToken.user_id == user_id)
        )
    ).scalar_one()
    token_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    expired_resp = await client.post(
        "/api/v1/accounts/activate",
        json={"token": token_row.token},
    )
    assert expired_resp.status_code == 400

    resend_resp = await client.post(
        "/api/v1/accounts/resend-activation",
        json={"email": email},
    )
    assert resend_resp.status_code == 200

    new_token_row = (
        await db_session.execute(
            select(ActivationToken).where(ActivationToken.user_id == user_id)
        )
    ).scalar_one()
    assert new_token_row.token != token_row.token
    assert _as_utc(new_token_row.expires_at) > datetime.now(timezone.utc)


async def test_change_and_reset_password(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    email = "pwduser@example.com"
    old_password = "OldPassword123"
    new_password = "NewPassword456"
    reset_password = "ResetPassword789"

    reg_resp = await client.post(
        "/api/v1/accounts/register",
        json={"email": email, "password": old_password},
    )
    assert reg_resp.status_code == 201
    user_id = reg_resp.json()["id"]

    token_row = (
        await db_session.execute(
            select(ActivationToken).where(ActivationToken.user_id == user_id)
        )
    ).scalar_one()
    token_row.expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    await db_session.commit()

    activate_resp = await client.post(
        "/api/v1/accounts/activate", json={"token": token_row.token}
    )
    assert activate_resp.status_code == 200

    login_resp = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": old_password},
    )
    assert login_resp.status_code == 200
    access_token = login_resp.json()["access_token"]

    change_resp = await client.post(
        "/api/v1/accounts/change-password",
        headers=_auth_headers(access_token),
        json={
            "current_password": old_password,
            "new_password": new_password,
        },
    )
    assert change_resp.status_code == 200

    login_new = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": new_password},
    )
    assert login_new.status_code == 200

    forgot_resp = await client.post(
        "/api/v1/accounts/forgot-password",
        json={"email": email},
    )
    assert forgot_resp.status_code == 200

    reset_row = (
        await db_session.execute(
            select(PasswordResetToken).where(PasswordResetToken.user_id == user_id)
        )
    ).scalar_one()
    reset_row.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    await db_session.commit()

    reset_resp = await client.post(
        "/api/v1/accounts/reset-password",
        json={"token": reset_row.token, "new_password": reset_password},
    )
    assert reset_resp.status_code == 200

    login_after_reset = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": reset_password},
    )
    assert login_after_reset.status_code == 200


async def test_admin_permissions_and_protected_docs(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    for doc_path in ("/openapi.json", "/docs", "/redoc"):
        unauth_doc = await client.get(doc_path)
        assert unauth_doc.status_code == 401

    regular_user = await register_user(
        db_session,
        UserRegisterRequest(email="user@example.com", password="Password123"),
    )
    regular_user.is_active = True

    admin_user = await register_user(
        db_session,
        UserRegisterRequest(email="admin@example.com", password="AdminPassword123"),
    )
    admin_user.is_active = True
    await db_session.commit()

    updated_admin = await set_user_group(
        db_session, admin_user, UserGroupEnum.ADMIN
    )
    assert updated_admin.group.name == UserGroupEnum.ADMIN

    user_login = await client.post(
        "/api/v1/accounts/login",
        json={"email": "user@example.com", "password": "Password123"},
    )
    assert user_login.status_code == 200
    user_token = user_login.json()["access_token"]

    forbidden_resp = await client.patch(
        f"/api/v1/accounts/users/{regular_user.id}",
        headers=_auth_headers(user_token),
        json={"group_name": UserGroupEnum.MODERATOR.value},
    )
    assert forbidden_resp.status_code == 403

    auth_openapi = await client.get(
        "/openapi.json",
        headers=_auth_headers(user_token),
    )
    assert auth_openapi.status_code == 200

    admin_login = await client.post(
        "/api/v1/accounts/login",
        json={"email": "admin@example.com", "password": "AdminPassword123"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]

    promote_resp = await client.patch(
        f"/api/v1/accounts/users/{regular_user.id}",
        headers=_auth_headers(admin_token),
        json={"group_name": UserGroupEnum.MODERATOR.value},
    )
    assert promote_resp.status_code == 200
    assert promote_resp.json()["group"]["name"] == UserGroupEnum.MODERATOR.value
