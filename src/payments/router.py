from datetime import datetime

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user, require_groups
from src.accounts.models import User, UserGroupEnum
from src.core.database import get_db
from src.payments.models import Payment, PaymentStatusEnum
from src.payments.schemas import (
    PaymentConfirmRequest,
    PaymentCreateRequest,
    PaymentItemResponse,
    PaymentListResponse,
    PaymentResponse,
    WebhookAckResponse,
)
from src.payments.service import (
    confirm_payment,
    create_payment,
    get_payment_by_id,
    handle_stripe_webhook,
    list_all_payments,
    list_user_payments,
    refund_payment,
)

router = APIRouter(prefix="/payments", tags=["Payments"])


def _to_payment_response(
    payment: Payment,
    checkout_url: str | None = None,
) -> PaymentResponse:
    return PaymentResponse(
        id=payment.id,
        user_id=payment.user_id,
        order_id=payment.order_id,
        amount=payment.amount,
        status=payment.status,
        external_payment_id=payment.external_payment_id,
        checkout_url=checkout_url,
        created_at=payment.created_at,
        items=[PaymentItemResponse.model_validate(item) for item in payment.items],
    )


@router.get(
    "/admin/all",
    response_model=PaymentListResponse,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def list_all_payments_admin_endpoint(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    user_id: int | None = Query(None, gt=0),
    status_filter: PaymentStatusEnum | None = Query(None, alias="status"),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> PaymentListResponse:
    payments, total = await list_all_payments(
        db=db,
        page=page,
        size=size,
        user_id=user_id,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )
    return PaymentListResponse(
        items=[_to_payment_response(payment) for payment in payments],
        total=total,
        page=page,
        size=size,
    )


@router.post(
    "/admin/{payment_id}/refund",
    response_model=PaymentResponse,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def refund_payment_admin_endpoint(
    payment_id: int,
    db: AsyncSession = Depends(get_db),
) -> PaymentResponse:
    try:
        payment = await refund_payment(db=db, payment_id=payment_id)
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
    return _to_payment_response(payment)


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
        payment, checkout_url = await create_payment(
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
    return _to_payment_response(payment, checkout_url=checkout_url)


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
    return _to_payment_response(payment)


@router.post("/webhook", response_model=WebhookAckResponse)
async def stripe_webhook_endpoint(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
) -> WebhookAckResponse:
    raw_body = await request.body()
    try:
        result = await handle_stripe_webhook(
            db=db,
            payload=raw_body,
            sig_header=stripe_signature,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return WebhookAckResponse(status=result)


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
        items=[_to_payment_response(payment) for payment in payments],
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
    return _to_payment_response(payment)
