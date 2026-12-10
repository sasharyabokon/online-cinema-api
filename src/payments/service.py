from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.orders.models import Order, OrderStatusEnum
from src.payments.models import Payment, PaymentStatusEnum


async def get_payment_by_id(
    db: AsyncSession,
    payment_id: int,
    user_id: int | None = None,
) -> Payment | None:
    stmt: Select[Any] = select(Payment).where(Payment.id == payment_id)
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
    stmt: Select[Any] = select(Payment).where(Payment.user_id == user_id)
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


async def create_payment(
    db: AsyncSession,
    user_id: int,
    order_id: int,
) -> Payment:
    order_res = await db.execute(
        select(Order).where(
            Order.id == order_id,
            Order.user_id == user_id,
        )
    )
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Order not found")

    if order.status != OrderStatusEnum.PENDING:
        raise ValueError("Payment can only be created for pending orders")

    if order.total_amount <= Decimal("0.00"):
        raise ValueError("Order total amount must be positive")

    payment = Payment(
        user_id=user_id,
        order_id=order.id,
        amount=order.total_amount,
        status=PaymentStatusEnum.PENDING,
        external_payment_id=f"pay_{uuid4().hex}",
    )
    db.add(payment)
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

    order_res = await db.execute(select(Order).where(Order.id == payment.order_id))
    order = order_res.scalar_one_or_none()
    if order is None:
        raise LookupError("Associated order not found")

    if not success:
        payment.status = PaymentStatusEnum.FAILED
        await db.commit()
        await db.refresh(payment)
        return payment

    if order.status == OrderStatusEnum.CANCELED:
        raise ValueError("Cannot pay for a canceled order")

    payment.status = PaymentStatusEnum.SUCCEEDED
    order.status = OrderStatusEnum.PAID
    await db.commit()
    await db.refresh(payment)
    return payment
