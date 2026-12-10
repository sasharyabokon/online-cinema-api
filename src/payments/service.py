from datetime import datetime
from decimal import Decimal
import json
import logging
from typing import Any
from uuid import uuid4

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.accounts.models import User
from src.accounts.tasks import send_order_payment_email
from src.core.config import settings
from src.orders.models import Order, OrderItem, OrderStatusEnum
from src.payments.models import Payment, PaymentItem, PaymentStatusEnum

logger = logging.getLogger(__name__)

DECLINED_PAYMENT_MESSAGE = (
    "Payment was declined or canceled. Try a different payment method."
)


def _payment_load_options() -> tuple[Any, ...]:
    return (selectinload(Payment.items),)


def _order_item_price(order_item: OrderItem) -> Decimal:
    price = getattr(order_item, "price_at_purchase", None)
    if price is None:
        price = getattr(order_item, "price_at_order", Decimal("0.00"))
    return Decimal(str(price))


def _enqueue_payment_confirmation_email(
    recipient_email: str | None,
    order_id: int,
    amount: Decimal,
) -> None:
    if not recipient_email:
        return
    try:
        send_order_payment_email.delay(recipient_email, order_id, str(amount))
    except Exception:
        logger.warning(
            "Failed to enqueue payment confirmation email for order #%s",
            order_id,
            exc_info=True,
        )


async def get_payment_by_id(
    db: AsyncSession,
    payment_id: int,
    user_id: int | None = None,
) -> Payment | None:
    stmt: Select[Any] = (
        select(Payment)
        .options(*_payment_load_options())
        .where(Payment.id == payment_id)
    )
    if user_id is not None:
        stmt = stmt.where(Payment.user_id == user_id)

    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_user_payments(
    db: AsyncSession,
    user_id: int,
    page: int = 1,
    size: int = 10,
    status_filter: PaymentStatusEnum | None = None,
) -> tuple[list[Payment], int]:
    stmt: Select[Any] = (
        select(Payment)
        .options(*_payment_load_options())
        .where(Payment.user_id == user_id)
    )
    count_stmt: Select[Any] = select(func.count(Payment.id)).where(
        Payment.user_id == user_id
    )

    if status_filter is not None:
        stmt = stmt.where(Payment.status == status_filter)
        count_stmt = count_stmt.where(Payment.status == status_filter)

    stmt = (
        stmt.order_by(Payment.created_at.desc(), Payment.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )

    total_res = await db.execute(count_stmt)
    total: int = total_res.scalar_one()

    payments_res = await db.execute(stmt)
    payments: list[Payment] = list(payments_res.scalars().all())
    return payments, total


async def list_all_payments(
    db: AsyncSession,
    page: int = 1,
    size: int = 10,
    user_id: int | None = None,
    status_filter: PaymentStatusEnum | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[Payment], int]:
    stmt: Select[Any] = select(Payment).options(*_payment_load_options())
    count_stmt: Select[Any] = select(func.count(Payment.id))

    if user_id is not None:
        stmt = stmt.where(Payment.user_id == user_id)
        count_stmt = count_stmt.where(Payment.user_id == user_id)

    if status_filter is not None:
        stmt = stmt.where(Payment.status == status_filter)
        count_stmt = count_stmt.where(Payment.status == status_filter)

    if date_from is not None:
        stmt = stmt.where(Payment.created_at >= date_from)
        count_stmt = count_stmt.where(Payment.created_at >= date_from)

    if date_to is not None:
        stmt = stmt.where(Payment.created_at <= date_to)
        count_stmt = count_stmt.where(Payment.created_at <= date_to)

    stmt = (
        stmt.order_by(Payment.created_at.desc(), Payment.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )

    total_res = await db.execute(count_stmt)
    total: int = total_res.scalar_one()

    payments_res = await db.execute(stmt)
    payments: list[Payment] = list(payments_res.scalars().all())
    return payments, total


def _create_stripe_checkout(
    payment_id: int,
    order_id: int,
    user_id: int,
    amount: Decimal,
) -> tuple[str, str | None]:
    fallback_id = f"cs_local_{uuid4().hex}"
    secret_key = getattr(settings, "STRIPE_SECRET_KEY", "")
    if not secret_key:
        return fallback_id, None

    import stripe  # type: ignore[import-not-found]

    stripe.api_key = secret_key
    unit_amount = int((amount * Decimal("100")).quantize(Decimal("1")))
    session = stripe.checkout.Session.create(
        mode="payment",
        line_items=[
            {
                "price_data": {
                    "currency": "usd",
                    "product_data": {
                        "name": f"Online Cinema Order #{order_id}",
                    },
                    "unit_amount": unit_amount,
                },
                "quantity": 1,
            }
        ],
        metadata={
            "payment_id": str(payment_id),
            "order_id": str(order_id),
            "user_id": str(user_id),
        },
        success_url=getattr(
            settings,
            "STRIPE_SUCCESS_URL",
            "http://localhost:8000/api/v1/payments/success",
        ),
        cancel_url=getattr(
            settings,
            "STRIPE_CANCEL_URL",
            "http://localhost:8000/api/v1/payments/cancel",
        ),
    )
    return str(session.id), getattr(session, "url", None)


async def create_payment(
    db: AsyncSession,
    user_id: int,
    order_id: int,
) -> tuple[Payment, str | None]:
    order_res = await db.execute(
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.movie))
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Order not found")

    if order.status != OrderStatusEnum.PENDING:
        raise ValueError("Payment can only be created for pending orders")

    if not order.items:
        raise ValueError("Cannot create payment for an empty order")

    recalculated_total = sum(
        (_order_item_price(item) for item in order.items),
        Decimal("0.00"),
    )
    if recalculated_total <= Decimal("0.00"):
        raise ValueError("Order total amount must be positive")

    order.total_amount = recalculated_total

    payment = Payment(
        user_id=user_id,
        order_id=order.id,
        amount=recalculated_total,
        status=PaymentStatusEnum.PENDING,
        external_payment_id=f"cs_pending_{uuid4().hex}",
    )
    db.add(payment)
    await db.flush()

    for order_item in order.items:
        db.add(
            PaymentItem(
                payment_id=payment.id,
                order_item_id=order_item.id,
                price_at_payment=_order_item_price(order_item),
            )
        )

    external_id, checkout_url = _create_stripe_checkout(
        payment_id=payment.id,
        order_id=order.id,
        user_id=user_id,
        amount=recalculated_total,
    )
    payment.external_payment_id = external_id

    await db.commit()
    created = await get_payment_by_id(db, payment.id, user_id=user_id)
    assert created is not None
    return created, checkout_url


async def _mark_payment_succeeded(
    db: AsyncSession,
    payment: Payment,
) -> Payment:
    order_res = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Associated order not found")

    if order.status == OrderStatusEnum.CANCELED:
        raise ValueError("Cannot complete payment for a canceled order")

    user_res = await db.execute(select(User).where(User.id == payment.user_id))
    user = user_res.scalar_one_or_none()

    payment.status = PaymentStatusEnum.SUCCESSFUL
    order.status = OrderStatusEnum.PAID
    await db.commit()
    await db.refresh(payment)

    _enqueue_payment_confirmation_email(
        recipient_email=user.email if user is not None else None,
        order_id=order.id,
        amount=payment.amount,
    )
    return payment


async def _mark_payment_canceled(
    db: AsyncSession,
    payment: Payment,
) -> Payment:
    payment.status = PaymentStatusEnum.CANCELED
    await db.commit()
    await db.refresh(payment)
    return payment


async def confirm_payment(
    db: AsyncSession,
    payment_id: int,
    user_id: int,
    external_payment_id: str,
    success: bool,
) -> Payment:
    payment = await get_payment_by_id(db, payment_id, user_id=user_id)
    if payment is None:
        raise LookupError("Payment not found")

    if payment.external_payment_id != external_payment_id:
        raise ValueError("Invalid external payment ID")

    if payment.status != PaymentStatusEnum.PENDING:
        raise ValueError("Only pending payments can be confirmed")

    if not success:
        await _mark_payment_canceled(db, payment)
        raise ValueError(DECLINED_PAYMENT_MESSAGE)

    return await _mark_payment_succeeded(db, payment)


async def refund_payment(
    db: AsyncSession,
    payment_id: int,
) -> Payment:
    payment = await get_payment_by_id(db, payment_id)
    if payment is None:
        raise LookupError("Payment not found")

    if payment.status != PaymentStatusEnum.SUCCESSFUL:
        raise ValueError("Only successful payments can be refunded")

    order_res = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = order_res.scalar_one_or_none()

    payment.status = PaymentStatusEnum.REFUNDED
    if order is not None and order.status == OrderStatusEnum.PAID:
        order.status = OrderStatusEnum.CANCELED

    await db.commit()
    refreshed = await get_payment_by_id(db, payment.id)
    assert refreshed is not None
    return refreshed


async def handle_stripe_webhook(
    db: AsyncSession,
    payload: bytes,
    sig_header: str | None,
) -> str:
    webhook_secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")
    if webhook_secret:
        import stripe  # type: ignore[import-not-found]

        event = stripe.Webhook.construct_event(
            payload=payload,
            sig_header=sig_header or "",
            secret=webhook_secret,
        )
    else:
        event = json.loads(payload.decode("utf-8"))

    event_type: str = event.get("type", "")
    data_obj: dict[str, Any] = event.get("data", {}).get("object", {})
    external_id: str | None = data_obj.get("id")

    if not external_id:
        return "ignored_no_id"

    res = await db.execute(
        select(Payment)
        .options(*_payment_load_options())
        .where(Payment.external_payment_id == external_id)
    )
    payment = res.scalar_one_or_none()
    if payment is None:
        return "ignored_unknown_payment"

    if event_type == "checkout.session.completed":
        if payment.status == PaymentStatusEnum.PENDING:
            await _mark_payment_succeeded(db, payment)
        return "marked_successful"

    if event_type in ("checkout.session.expired", "payment_intent.payment_failed"):
        if payment.status == PaymentStatusEnum.PENDING:
            await _mark_payment_canceled(db, payment)
        return "marked_canceled"

    if event_type == "charge.refunded":
        payment.status = PaymentStatusEnum.REFUNDED
        await db.commit()
        return "marked_refunded"

    return f"ignored_{event_type}"
