from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user
from src.accounts.models import User
from src.core.database import get_db
from src.payments.models import PaymentStatusEnum
from src.payments.schemas import (
    PaymentConfirmRequest,
    PaymentCreateRequest,
    PaymentListResponse,
    PaymentResponse,
)
from src.payments.service import (
    confirm_payment,
    create_payment,
    get_payment_by_id,
    list_user_payments,
)

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.post(
    "",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_payment_endpoint(
    payload: PaymentCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    try:
        payment = await create_payment(
            db,
            user_id=current_user.id,
            order_id=payload.order_id,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return PaymentResponse.model_validate(payment)


@router.post("/{payment_id}/confirm", response_model=PaymentResponse)
async def confirm_payment_endpoint(
    payment_id: int,
    payload: PaymentConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    try:
        payment = await confirm_payment(
            db,
            payment_id=payment_id,
            user_id=current_user.id,
            external_payment_id=payload.external_payment_id,
            success=payload.success,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return PaymentResponse.model_validate(payment)


@router.get("", response_model=PaymentListResponse)
async def list_payments_endpoint(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    status_filter: PaymentStatusEnum | None = Query(None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaymentListResponse:
    payments, total = await list_user_payments(
        db,
        user_id=current_user.id,
        page=page,
        size=size,
        status_filter=status_filter,
    )
    return PaymentListResponse(
        items=[PaymentResponse.model_validate(payment) for payment in payments],
        total=total,
        page=page,
        size=size,
    )


@router.get("/{payment_id}", response_model=PaymentResponse)
async def get_payment_endpoint(
    payment_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    payment = await get_payment_by_id(db, payment_id, user_id=current_user.id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return PaymentResponse.model_validate(payment)
