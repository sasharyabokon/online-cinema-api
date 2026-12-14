from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group
from src.movies.models import Certification, Genre, Movie
from src.orders.models import Order, OrderItem, OrderStatusEnum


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


async def _create_sample_movies(
    db_session: AsyncSession,
) -> tuple[Movie, Movie]:
    cert = Certification(name="PG-13")
    genre = Genre(name="Sci-Fi")
    db_session.add_all([cert, genre])
    await db_session.commit()
    await db_session.refresh(cert)
    await db_session.refresh(genre)

    m1 = Movie(
        name="Dune",
        year=2021,
        time=155,
        imdb=8.0,
        votes=800000,
        description="Arrakis desert planet",
        price=Decimal("10.00"),
        certification_id=cert.id,
        genres=[genre],
    )
    m2 = Movie(
        name="Blade Runner 2049",
        year=2017,
        time=164,
        imdb=8.0,
        votes=600000,
        description="Neo-noir sci-fi",
        price=Decimal("7.50"),
        certification_id=cert.id,
        genres=[genre],
    )
    db_session.add_all([m1, m2])
    await db_session.commit()
    await db_session.refresh(m1)
    await db_session.refresh(m2)
    return m1, m2


async def test_cart_add_get_remove_clear_and_errors(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    unauth_resp = await client.get("/api/v1/cart")
    assert unauth_resp.status_code == 401

    _, token = await _create_active_user_and_token(
        client, db_session, "cartuser@example.com"
    )
    m1, m2 = await _create_sample_movies(db_session)

    empty_resp = await client.get("/api/v1/cart", headers=_auth_headers(token))
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {
        "items": [],
        "total_items": 0,
        "total_price": "0.00",
    }

    missing_movie_resp = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": 999999},
    )
    assert missing_movie_resp.status_code == 404

    add_1 = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m1.id},
    )
    assert add_1.status_code == 201
    assert add_1.json()["movie_id"] == m1.id

    duplicate_resp = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m1.id},
    )
    assert duplicate_resp.status_code == 400

    add_2 = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m2.id},
    )
    assert add_2.status_code == 201

    cart_resp = await client.get("/api/v1/cart", headers=_auth_headers(token))
    assert cart_resp.status_code == 200
    cart_data = cart_resp.json()
    assert cart_data["total_items"] == 2
    assert Decimal(cart_data["total_price"]) == Decimal("17.50")

    del_one = await client.delete(
        f"/api/v1/cart/items/{m1.id}",
        headers=_auth_headers(token),
    )
    assert del_one.status_code == 204

    del_missing = await client.delete(
        f"/api/v1/cart/items/{m1.id}",
        headers=_auth_headers(token),
    )
    assert del_missing.status_code == 404

    clear_resp = await client.delete("/api/v1/cart", headers=_auth_headers(token))
    assert clear_resp.status_code == 204

    after_clear = await client.get("/api/v1/cart", headers=_auth_headers(token))
    assert after_clear.status_code == 200
    assert after_clear.json()["total_items"] == 0


async def test_cart_blocks_already_purchased_movie(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    user_id, token = await _create_active_user_and_token(
        client, db_session, "buyer@example.com"
    )
    m1, _ = await _create_sample_movies(db_session)

    paid_order = Order(
        user_id=user_id,
        status=OrderStatusEnum.PAID,
        total_amount=m1.price,
    )
    db_session.add(paid_order)
    await db_session.flush()

    order_item = OrderItem(
        order_id=paid_order.id,
        movie_id=m1.id,
        price_at_purchase=m1.price,
    )
    db_session.add(order_item)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": m1.id},
    )
    assert resp.status_code == 400
