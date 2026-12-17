from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group
from src.cart.models import CartItem
from src.movies.models import Certification, Genre, Movie
from src.orders.models import OrderStatusEnum


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_active_user_and_token(
    client: AsyncClient,
    db_session: AsyncSession,
    email: str,
    password: str = "Password123",
    role: UserGroupEnum = UserGroupEnum.USER,
) -> tuple[int, str]:
    user = await register_user(
        db_session,
        UserRegisterRequest(email=email, password=password),
    )
    user.is_active = True
    await db_session.commit()

    if role != UserGroupEnum.USER:
        await set_user_group(db_session, user, role)

    login_resp = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    return user.id, login_resp.json()["access_token"]


async def _create_movies(db_session: AsyncSession) -> tuple[Movie, Movie]:
    cert = Certification(name="R")
    genre = Genre(name="Thriller")
    db_session.add_all([cert, genre])
    await db_session.commit()
    await db_session.refresh(cert)
    await db_session.refresh(genre)

    m1 = Movie(
        name="Prisoners",
        year=2013,
        time=153,
        imdb=8.1,
        votes=750000,
        description="Missing daughter investigation",
        price=Decimal("11.00"),
        certification_id=cert.id,
        genres=[genre],
    )
    m2 = Movie(
        name="Zodiac",
        year=2007,
        time=157,
        imdb=7.7,
        votes=600000,
        description="San Francisco serial killer cipher",
        price=Decimal("8.00"),
        certification_id=cert.id,
        genres=[genre],
    )
    db_session.add_all([m1, m2])
    await db_session.commit()
    await db_session.refresh(m1)
    await db_session.refresh(m2)
    return m1, m2


async def test_order_create_list_detail_cancel_and_cart_cleared(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    unauth = await client.get("/api/v1/orders")
    assert unauth.status_code == 401

    user_id, token = await _create_active_user_and_token(
        client, db_session, "orderuser@example.com"
    )
    m1, m2 = await _create_movies(db_session)

    empty_order_resp = await client.post(
        "/api/v1/orders",
        headers=_auth_headers(token),
    )
    assert empty_order_resp.status_code == 400

    await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m1.id},
    )
    await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m2.id},
    )

    create_resp = await client.post(
        "/api/v1/orders",
        headers=_auth_headers(token),
    )
    assert create_resp.status_code == 201
    order_data = create_resp.json()
    order_id = order_data["id"]
    assert order_data["user_id"] == user_id
    assert order_data["status"] == OrderStatusEnum.PENDING.value
    assert Decimal(order_data["total_amount"]) == Decimal("19.00")
    assert len(order_data["items"]) == 2

    remaining_cart = (
        await db_session.execute(
            select(CartItem).where(CartItem.user_id == user_id)
        )
    ).scalars().all()
    assert len(remaining_cart) == 0

    list_resp = await client.get(
        "/api/v1/orders",
        headers=_auth_headers(token),
        params={"status": OrderStatusEnum.PENDING.value},
    )
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    detail_resp = await client.get(
        f"/api/v1/orders/{order_id}",
        headers=_auth_headers(token),
    )
    assert detail_resp.status_code == 200
    assert detail_resp.json()["id"] == order_id

    cancel_resp = await client.post(
        f"/api/v1/orders/{order_id}/cancel",
        headers=_auth_headers(token),
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == OrderStatusEnum.CANCELED.value

    cancel_again = await client.post(
        f"/api/v1/orders/{order_id}/cancel",
        headers=_auth_headers(token),
    )
    assert cancel_again.status_code == 400

    missing_order = await client.get(
        "/api/v1/orders/999999",
        headers=_auth_headers(token),
    )
    assert missing_order.status_code == 404


async def test_order_blocks_duplicate_pending_movie_and_admin_list(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    user_id, user_token = await _create_active_user_and_token(
        client, db_session, "duporder@example.com"
    )
    _, mod_token = await _create_active_user_and_token(
        client, db_session, "modorder@example.com", role=UserGroupEnum.MODERATOR
    )
    m1, _ = await _create_movies(db_session)

    await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(user_token),
        json={"movie_id": m1.id},
    )
    first_order = await client.post(
        "/api/v1/orders",
        headers=_auth_headers(user_token),
    )
    assert first_order.status_code == 201

    await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(user_token),
        json={"movie_id": m1.id},
    )
    dup_order = await client.post(
        "/api/v1/orders",
        headers=_auth_headers(user_token),
    )
    assert dup_order.status_code == 400

    forbidden_admin = await client.get(
        "/api/v1/orders/admin/all",
        headers=_auth_headers(user_token),
    )
    assert forbidden_admin.status_code == 403

    admin_list = await client.get(
        "/api/v1/orders/admin/all",
        headers=_auth_headers(mod_token),
        params={"user_id": user_id},
    )
    assert admin_list.status_code == 200
    assert admin_list.json()["total"] == 1
