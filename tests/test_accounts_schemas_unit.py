from datetime import date

import pytest
from pydantic import ValidationError

from src.accounts.models import GenderEnum, UserGroupEnum
from src.accounts.schemas import (
    ActivateAccountRequest,
    AdminUserUpdateRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LogoutRequest,
    RefreshTokenRequest,
    ResendActivationRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    UserLoginRequest,
    UserProfileUpdateRequest,
    UserRegisterRequest,
)


def test_user_register_request_valid_and_invalid() -> None:
    valid = UserRegisterRequest(email="user@example.com", password="StrongPassword123")
    assert valid.email == "user@example.com"
    assert valid.password == "StrongPassword123"

    with pytest.raises(ValidationError):
        UserRegisterRequest(email="not-an-email", password="StrongPassword123")

    with pytest.raises(ValidationError):
        UserRegisterRequest(email="user@example.com", password="123")

    with pytest.raises(ValidationError):
        UserRegisterRequest(email="user@example.com", password="x" * 129)


def test_user_login_and_token_schemas() -> None:
    login = UserLoginRequest(email="user@example.com", password="secret")
    assert login.email == "user@example.com"

    tokens = TokenPairResponse(access_token="acc", refresh_token="ref")
    assert tokens.token_type == "bearer"

    refresh = RefreshTokenRequest(refresh_token="ref_token")
    assert refresh.refresh_token == "ref_token"

    with pytest.raises(ValidationError):
        LogoutRequest(refresh_token="")


def test_activation_and_password_schemas() -> None:
    with pytest.raises(ValidationError):
        ActivateAccountRequest(token="")

    resend = ResendActivationRequest(email="user@example.com")
    assert resend.email == "user@example.com"

    forgot = ForgotPasswordRequest(email="user@example.com")
    assert forgot.email == "user@example.com"

    change_pwd = ChangePasswordRequest(
        current_password="OldPassword1",
        new_password="NewPassword1",
    )
    assert change_pwd.new_password == "NewPassword1"

    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="", new_password="NewPassword1")

    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="OldPassword1", new_password="short")

    with pytest.raises(ValidationError):
        ResetPasswordRequest(token="", new_password="NewPassword1")


def test_profile_and_admin_update_schemas() -> None:
    profile = UserProfileUpdateRequest(
        first_name="Olena",
        last_name="Koval",
        gender=GenderEnum.WOMAN,
        date_of_birth=date(1998, 5, 14),
        info="Bio",
    )
    assert profile.gender == GenderEnum.WOMAN

    admin_update = AdminUserUpdateRequest(
        group_name=UserGroupEnum.MODERATOR,
        is_active=True,
    )
    assert admin_update.group_name == UserGroupEnum.MODERATOR
    assert admin_update.is_active is True
