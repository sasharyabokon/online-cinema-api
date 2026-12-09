from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user, require_groups
from src.accounts.models import User, UserGroupEnum
from src.accounts.schemas import (
    ActivateAccountRequest,
    AdminUserUpdateRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LogoutRequest,
    MessageResponse,
    RefreshTokenRequest,
    ResendActivationRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    UserLoginRequest,
    UserProfileUpdateRequest,
    UserRegisterRequest,
    UserResponse,
)
from src.accounts.service import (
    activate_user,
    authenticate_user,
    change_password,
    create_password_reset_token,
    get_user_by_email,
    get_user_by_id,
    issue_token_pair,
    logout_user,
    refresh_tokens,
    register_user,
    resend_activation_token,
    reset_password,
    set_user_group,
    update_user_profile,
)
from src.core.database import get_db

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        return await register_user(db, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/activate", response_model=UserResponse)
async def activate(
    payload: ActivateAccountRequest,
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        return await activate_user(db, payload.token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/resend-activation", response_model=MessageResponse)
async def resend_activation(
    payload: ResendActivationRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await resend_activation_token(db, payload.email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MessageResponse(detail="Activation token sent")


@router.post("/login", response_model=TokenPairResponse)
async def login(
    payload: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenPairResponse:
    user = await authenticate_user(db, payload.email, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is not activated",
        )

    access_token, refresh_token = await issue_token_pair(db, user)
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh(
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenPairResponse:
    tokens = await refresh_tokens(db, payload.refresh_token)
    if tokens is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )
    access_token, refresh_token = tokens
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(
    payload: LogoutRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await logout_user(db, payload.refresh_token)
    return MessageResponse(detail="Logged out successfully")


@router.post("/change-password", response_model=MessageResponse)
async def change_user_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await change_password(
            db, current_user, payload.current_password, payload.new_password
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MessageResponse(detail="Password updated successfully")


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    user = await get_user_by_email(db, payload.email)
    if user is not None and user.is_active:
        await create_password_reset_token(db, user)
    return MessageResponse(
        detail="If the email is registered and active, a reset token has been sent"
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_user_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    try:
        await reset_password(db, payload.token, payload.new_password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MessageResponse(detail="Password reset successfully")


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.patch("/me/profile", response_model=UserResponse)
async def update_me_profile(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await update_user_profile(db, current_user, payload)


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    dependencies=[Depends(require_groups(UserGroupEnum.ADMIN))],
)
async def admin_update_user(
    user_id: int,
    payload: AdminUserUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> User:
    target_user = await get_user_by_id(db, user_id)
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    if payload.group_name is not None:
        target_user = await set_user_group(db, target_user, payload.group_name)
    if payload.is_active is not None:
        target_user.is_active = payload.is_active
        await db.commit()
        refreshed = await get_user_by_id(db, target_user.id)
        assert refreshed is not None
        target_user = refreshed
    return target_user
