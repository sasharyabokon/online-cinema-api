from datetime import datetime
from decimal import Decimal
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
    return Decimal(str(order_item.price_at_purchase))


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


def _get_stripe_client() -> Any:
    import stripe  # type: ignore[import-not-found]

    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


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
    if not settings.STRIPE_SECRET_KEY:
        return fallback_id, None

    stripe = _get_stripe_client()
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
        success_url=settings.STRIPE_SUCCESS_URL,
        cancel_url=settings.STRIPE_CANCEL_URL,
    )
    return str(session.id), getattr(session, "url", None)


async def create_payment(
    db: AsyncSession,
    user_id: int,
    order_id: int,
) -> tuple[Payment, str | None]:
    order_stmt = (
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.movie))
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        order_stmt = order_stmt.with_for_update()

    order_res = await db.execute(order_stmt)
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Order not found")

    if order.status != OrderStatusEnum.PENDING:
        raise ValueError("Payment can only be created for pending orders")

    if not order.items:
        raise ValueError("Cannot create payment for an empty order")

    existing_pending_res = await db.execute(
        select(Payment)
        .options(*_payment_load_options())
        .where(
            Payment.order_id == order.id,
            Payment.user_id == user_id,
            Payment.status == PaymentStatusEnum.PENDING,
        )
        .order_by(Payment.id.desc())
        .limit(1)
    )
    existing_pending = existing_pending_res.scalar_one_or_none()
    if existing_pending is not None:
        checkout_url: str | None = None
        if (
            settings.STRIPE_SECRET_KEY
            and existing_pending.external_payment_id
            and not existing_pending.external_payment_id.startswith("cs_local_")
            and not existing_pending.external_payment_id.startswith("cs_pending_")
        ):
            stripe = _get_stripe_client()
            session = stripe.checkout.Session.retrieve(
                existing_pending.external_payment_id
            )
            checkout_url = getattr(session, "url", None)
        return existing_pending, checkout_url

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


async def _sync_payment_and_order_status(
    db: AsyncSession,
    payment: Payment,
    payment_status: PaymentStatusEnum,
    order_status: OrderStatusEnum | None = None,
    send_email: bool = False,
) -> Payment:
    order_res = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Associated order not found")

    if (
        payment_status == PaymentStatusEnum.SUCCESSFUL
        and order.status == OrderStatusEnum.CANCELED
    ):
        raise ValueError("Cannot complete payment for a canceled order")

    user: User | None = None
    if send_email:
        user_res = await db.execute(select(User).where(User.id == payment.user_id))
        user = user_res.scalar_one_or_none()

    payment.status = payment_status
    if order_status is not None:
        order.status = order_status

    await db.commit()
    await db.refresh(payment)

    if send_email:
        _enqueue_payment_confirmation_email(
            recipient_email=user.email if user is not None else None,
            order_id=order.id,
            amount=payment.amount,
        )
    return payment


async def _mark_payment_succeeded(
    db: AsyncSession,
    payment: Payment,
) -> Payment:
    return await _sync_payment_and_order_status(
        db=db,
        payment=payment,
        payment_status=PaymentStatusEnum.SUCCESSFUL,
        order_status=OrderStatusEnum.PAID,
        send_email=True,
    )


async def _mark_payment_canceled(
    db: AsyncSession,
    payment: Payment,
) -> Payment:
    return await _sync_payment_and_order_status(
        db=db,
        payment=payment,
        payment_status=PaymentStatusEnum.CANCELED,
        order_status=None,
        send_email=False,
    )


def _create_stripe_refund(payment: Payment) -> Any:
    if not settings.STRIPE_SECRET_KEY:
        raise ValueError("STRIPE_SECRET_KEY is not configured for Stripe refund")
    if not payment.external_payment_id or payment.external_payment_id.startswith(
        ("cs_local_", "cs_pending_")
    ):
        raise ValueError(
            "Payment does not have a valid Stripe payment reference for refund"
        )

    stripe = _get_stripe_client()
    refund_params: dict[str, Any] = {
        "metadata": {
            "payment_id": str(payment.id),
            "order_id": str(payment.order_id),
        }
    }
    if payment.external_payment_id.startswith("pi_"):
        refund_params["payment_intent"] = payment.external_payment_id
    elif payment.external_payment_id.startswith("ch_"):
        refund_params["charge"] = payment.external_payment_id
    else:
        session = stripe.checkout.Session.retrieve(payment.external_payment_id)
        payment_intent = getattr(session, "payment_intent", None)
        if not payment_intent:
            raise ValueError("Stripe checkout session has no payment_intent to refund")
        refund_params["payment_intent"] = payment_intent

    refund = stripe.Refund.create(**refund_params)
    refund_id = (
        refund.get("id")
        if isinstance(refund, dict)
        else getattr(refund, "id", None)
    )
    if not refund_id:
        raise RuntimeError("Stripe refund did not return a refund ID")
    return refund


async def refund_payment(
    db: AsyncSession,
    payment_id: int,
) -> Payment:
    payment = await get_payment_by_id(db, payment_id)
    if payment is None:
        raise LookupError("Payment not found")

    if payment.status != PaymentStatusEnum.SUCCESSFUL:
        raise ValueError("Only successful payments can be refunded")

    _create_stripe_refund(payment)

    await _sync_payment_and_order_status(
        db=db,
        payment=payment,
        payment_status=PaymentStatusEnum.REFUNDED,
        order_status=OrderStatusEnum.CANCELED,
        send_email=False,
    )
    refreshed = await get_payment_by_id(db, payment.id)
    assert refreshed is not None
    return refreshed


def _event_to_dict(event: Any) -> dict[str, Any]:
    if hasattr(event, "to_dict"):
        converted = event.to_dict()
        if isinstance(converted, dict):
            return converted
    if isinstance(event, dict):
        return event
    return {}


async def _find_payment_for_webhook(
    db: AsyncSession,
    data_obj: dict[str, Any],
) -> Payment | None:
    metadata = data_obj.get("metadata") or {}
    if isinstance(metadata, dict):
        raw_payment_id = metadata.get("payment_id")
        if raw_payment_id is not None:
            try:
                payment = await get_payment_by_id(db, int(raw_payment_id))
                if payment is not None:
                    return payment
            except (TypeError, ValueError):
                pass

    candidates: list[str] = []
    obj_id = data_obj.get("id")
    if isinstance(obj_id, str) and obj_id:
        candidates.append(obj_id)

    for field in ("checkout_session", "payment_intent", "latest_charge"):
        val = data_obj.get(field)
        if isinstance(val, str) and val:
            candidates.append(val)

    pi_candidates = [c for c in list(candidates) if c.startswith("pi_")]
    if settings.STRIPE_SECRET_KEY:
        stripe = _get_stripe_client()
        for pi_id in pi_candidates:
            try:
                sessions = stripe.checkout.Session.list(payment_intent=pi_id, limit=1)
                session_data = getattr(sessions, "data", None) or []
                for sess in session_data:
                    sid = (
                        sess.get("id")
                        if isinstance(sess, dict)
                        else getattr(sess, "id", None)
                    )
                    if isinstance(sid, str) and sid:
                        candidates.append(sid)
            except Exception:
                logger.warning(
                    "Failed to resolve checkout session for payment_intent %s",
                    pi_id,
                    exc_info=True,
                )
            try:
                pi_obj = stripe.PaymentIntent.retrieve(pi_id)
                pi_dict = _event_to_dict(pi_obj)
                pi_meta = pi_dict.get("metadata") or {}
                if isinstance(pi_meta, dict) and pi_meta.get("payment_id"):
                    try:
                        payment = await get_payment_by_id(
                            db, int(pi_meta["payment_id"])
                        )
                        if payment is not None:
                            return payment
                    except (TypeError, ValueError):
                        pass
                latest_charge = pi_dict.get("latest_charge")
                if isinstance(latest_charge, str) and latest_charge:
                    candidates.append(latest_charge)
            except Exception:
                logger.warning(
                    "Failed to retrieve payment_intent %s",
                    pi_id,
                    exc_info=True,
                )

    for candidate in dict.fromkeys(candidates):
        res = await db.execute(
            select(Payment)
            .options(*_payment_load_options())
            .where(Payment.external_payment_id == candidate)
        )
        payment = res.scalar_one_or_none()
        if payment is not None:
            return payment

    return None


async def handle_stripe_webhook(
    db: AsyncSession,
    payload: bytes,
    sig_header: str | None,
) -> str:
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise ValueError("STRIPE_WEBHOOK_SECRET is not configured")

    stripe = _get_stripe_client()
    event = stripe.Webhook.construct_event(
        payload=payload,
        sig_header=sig_header or "",
        secret=settings.STRIPE_WEBHOOK_SECRET,
    )

    event_dict = _event_to_dict(event)
    event_type: str = str(event_dict.get("type") or getattr(event, "type", "") or "")
    data_section = event_dict.get("data") or {}
    data_obj: dict[str, Any] = (
        data_section.get("object") if isinstance(data_section, dict) else {}
    ) or {}

    payment = await _find_payment_for_webhook(db, data_obj)
    if payment is None:
        return "ignored_unknown_payment"

    if event_type == "checkout.session.completed":
        if payment.status == PaymentStatusEnum.PENDING:
            await _mark_payment_succeeded(db, payment)
            return "marked_successful"
        return "already_processed"

    if event_type in ("checkout.session.expired", "payment_intent.payment_failed"):
        if payment.status == PaymentStatusEnum.PENDING:
            await _mark_payment_canceled(db, payment)
            return "marked_canceled"
        return "already_processed"

    if event_type == "charge.refunded":
        if payment.status != PaymentStatusEnum.REFUNDED:
            await _sync_payment_and_order_status(
                db=db,
                payment=payment,
                payment_status=PaymentStatusEnum.REFUNDED,
                order_status=OrderStatusEnum.CANCELED,
                send_email=False,
            )
            return "marked_refunded"
        return "already_processed"

    return f"ignored_{event_type}"
