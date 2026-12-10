from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.cart.models import CartItem
from src.movies.models import Movie
from src.orders.models import Order, OrderItem, OrderStatusEnum


def _order_load_options() -> tuple[Any, ...]:
    return (
        selectinload(Order.items)
        .selectinload(OrderItem.movie)
        .selectinload(Movie.certification),
        selectinload(Order.items)
        .selectinload(OrderItem.movie)
        .selectinload(Movie.genres),
    )


async def get_order_by_id(
    db: AsyncSession,
    order_id: int,
    user_id: int | None = None,
) -> Order | None:
    stmt: Select[Any] = (
        select(Order).options(*_order_load_options()).where(Order.id == order_id)
    )
    if user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)

    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_user_orders(
    db: AsyncSession,
    user_id: int,
    page: int = 1,
    size: int = 10,
    status_filter: OrderStatusEnum | None = None,
) -> tuple[list[Order], int]:
    stmt: Select[Any] = (
        select(Order).options(*_order_load_options()).where(Order.user_id == user_id)
    )
    count_stmt: Select[Any] = select(func.count(Order.id)).where(
        Order.user_id == user_id
    )

    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter)
        count_stmt = count_stmt.where(Order.status == status_filter)

    stmt = (
        stmt.order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )

    total_res = await db.execute(count_stmt)
    total: int = total_res.scalar_one()

    orders_res = await db.execute(stmt)
    orders: list[Order] = list(orders_res.scalars().unique().all())
    return orders, total


async def create_order_from_cart(db: AsyncSession, user_id: int) -> Order:
    cart_res = await db.execute(
        select(CartItem)
        .options(selectinload(CartItem.movie))
        .where(CartItem.user_id == user_id)
    )
    cart_items = list(cart_res.scalars().all())
    if not cart_items:
        raise ValueError("Cart is empty")

    movie_ids = [item.movie_id for item in cart_items]

    existing_items_res = await db.execute(
        select(OrderItem.movie_id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.user_id == user_id,
            Order.status.in_([OrderStatusEnum.PENDING, OrderStatusEnum.PAID]),
            OrderItem.movie_id.in_(movie_ids),
        )
    )
    blocked_movie_ids = set(existing_items_res.scalars().all())
    if blocked_movie_ids:
        raise ValueError(
            "Some movies from cart are already purchased or in a pending order"
        )

    total_amount = sum(
        (item.movie.price for item in cart_items),
        start=Decimal("0.00"),
    )

    order = Order(
        user_id=user_id,
        status=OrderStatusEnum.PENDING,
        total_amount=total_amount,
        items=[
            OrderItem(
                movie_id=item.movie_id,
                price_at_purchase=item.movie.price,
            )
            for item in cart_items
        ],
    )
    db.add(order)
    await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
    await db.commit()

    created = await get_order_by_id(db, order.id, user_id=user_id)
    assert created is not None
    return created


async def cancel_order(
    db: AsyncSession,
    order_id: int,
    user_id: int,
) -> Order:
    order = await get_order_by_id(db, order_id, user_id=user_id)
    if order is None:
        raise LookupError("Order not found")

    if order.status != OrderStatusEnum.PENDING:
        raise ValueError("Only pending orders can be canceled")

    order.status = OrderStatusEnum.CANCELED
    await db.commit()

    updated = await get_order_by_id(db, order.id, user_id=user_id)
    assert updated is not None
    return updated


async def is_movie_purchased(db: AsyncSession, movie_id: int) -> bool:
    res = await db.execute(
        select(OrderItem.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.movie_id == movie_id,
            Order.status == OrderStatusEnum.PAID,
        )
        .limit(1)
    )
    return res.scalar_one_or_none() is not None


async def list_all_orders(
    db: AsyncSession,
    page: int = 1,
    size: int = 10,
    user_id: int | None = None,
    status_filter: OrderStatusEnum | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[Order], int]:
    stmt: Select[Any] = select(Order).options(*_order_load_options())
    count_stmt: Select[Any] = select(func.count(Order.id))

    if user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)
        count_stmt = count_stmt.where(Order.user_id == user_id)

    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter)
        count_stmt = count_stmt.where(Order.status == status_filter)

    if date_from is not None:
        stmt = stmt.where(Order.created_at >= date_from)
        count_stmt = count_stmt.where(Order.created_at >= date_from)

    if date_to is not None:
        stmt = stmt.where(Order.created_at <= date_to)
        count_stmt = count_stmt.where(Order.created_at <= date_to)

    stmt = (
        stmt.order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )

    total_res = await db.execute(count_stmt)
    total: int = total_res.scalar_one()

    orders_res = await db.execute(stmt)
    orders: list[Order] = list(orders_res.scalars().unique().all())
    return orders, total
