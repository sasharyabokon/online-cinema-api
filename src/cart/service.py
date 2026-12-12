from decimal import Decimal
from typing import Any

from sqlalchemy import Select, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.cart.models import CartItem
from src.movies.models import Movie
from src.orders.models import Order, OrderItem, OrderStatusEnum


def _cart_item_load_options() -> tuple[Any, ...]:
    return (
        selectinload(CartItem.movie).selectinload(Movie.certification),
        selectinload(CartItem.movie).selectinload(Movie.genres),
    )


async def get_cart_items(db: AsyncSession, user_id: int) -> list[CartItem]:
    stmt: Select[Any] = (
        select(CartItem)
        .options(*_cart_item_load_options())
        .where(CartItem.user_id == user_id)
        .order_by(CartItem.created_at.desc(), CartItem.id.desc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().unique().all())


def calculate_cart_totals(items: list[CartItem]) -> tuple[int, Decimal]:
    total_items = len(items)
    total_price = sum(
        (item.movie.price for item in items),
        start=Decimal("0.00"),
    )
    return total_items, total_price


async def _is_movie_purchased_by_user(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
) -> bool:
    stmt = (
        select(OrderItem.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.user_id == user_id,
            Order.status == OrderStatusEnum.PAID,
            OrderItem.movie_id == movie_id,
        )
        .limit(1)
    )
    res = await db.execute(stmt)
    return res.scalar_one_or_none() is not None


async def add_movie_to_cart(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
) -> CartItem:
    movie_res = await db.execute(select(Movie).where(Movie.id == movie_id))
    if movie_res.scalar_one_or_none() is None:
        raise LookupError("Movie not found")

    if await _is_movie_purchased_by_user(db, user_id=user_id, movie_id=movie_id):
        raise ValueError(
            "You have already purchased this movie; repeat purchase is not allowed"
        )

    existing_res = await db.execute(
        select(CartItem).where(
            CartItem.user_id == user_id,
            CartItem.movie_id == movie_id,
        )
    )
    if existing_res.scalar_one_or_none() is not None:
        raise ValueError("Movie is already in the cart")

    cart_item = CartItem(user_id=user_id, movie_id=movie_id)
    db.add(cart_item)
    await db.commit()

    stmt: Select[Any] = (
        select(CartItem)
        .options(*_cart_item_load_options())
        .where(CartItem.id == cart_item.id)
    )
    created_res = await db.execute(stmt)
    created = created_res.scalar_one_or_none()
    assert created is not None
    return created


async def remove_movie_from_cart(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
) -> None:
    res = await db.execute(
        select(CartItem).where(
            CartItem.user_id == user_id,
            CartItem.movie_id == movie_id,
        )
    )
    cart_item = res.scalar_one_or_none()
    if cart_item is None:
        raise LookupError("Movie not found in cart")

    await db.delete(cart_item)
    await db.commit()


async def clear_cart(db: AsyncSession, user_id: int) -> None:
    await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
    await db.commit()
