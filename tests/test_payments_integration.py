from decimal import Decimal
import json

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group
from src.movies.models import Certification, Genre, Movie
from src.orders.models import Order, OrderStatusEnum
from src.payments.models import PaymentStatusEnum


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


async def _create_movie_and_pending_order(
    client: AsyncClient,
    db_session: AsyncSession,
    token: str,
) -> tuple[Movie, int]:
    cert = Certification(name="PG-13")
    genre = Genre(name="Drama")
    db_session.add_all([cert, genre])
    await db_session.commit()
    await db_session.refresh(cert)
    await db_session.refresh(genre)

    movie = Movie(
        name="Oppenheimer",
        year=2023,
        time=180,
        imdb=8.3,
        votes=700000,
        description="Theoretical physicist biography",
        price=Decimal("15.00"),
        certification_id=cert.id,
        genres=[genre],
    )
    db_session.add(movie)
    await db_session.commit()
    await db_session.refresh(movie)

    cart_resp = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": movie.id},
    )
    assert cart_resp.status_code == 201

    order_resp = await client.post(
        "/api/v1/orders",
        headers=_auth_headers(token),
    )
    assert order_resp.status_code == 201
    return movie, order_resp.json()["id"]


async def test_payment_create_confirm_and_blocks_repeat_purchase(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    unauth = await client.get("/api/v1/payments")
    assert unauth.status_code == 401

    _, token = await _create_active_user_and_token(
        client, db_session, "payer@example.com"
    )
    movie, order_id = await _create_movie_and_pending_order(
        client, db_session, token
    )

    create_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(token),
        json={"order_id": order_id},
    )
    assert create_resp.status_code == 201
    payment_data = create_resp.json()
    payment_id = payment_data["id"]
    ext_id = payment_data["external_payment_id"]
    assert payment_data["status"] == PaymentStatusEnum.PENDING.value
    assert Decimal(payment_data["amount"]) == Decimal("15.00")
    assert ext_id

    wrong_ext = await client.post(
        f"/api/v1/payments/{payment_id}/confirm",
        headers=_auth_headers(token),
        json={"external_payment_id": "cs_wrong", "success": True},
    )
    assert wrong_ext.status_code == 400

    confirm_resp = await client.post(
        f"/api/v1/payments/{payment_id}/confirm",
        headers=_auth_headers(token),
        json={"external_payment_id": ext_id, "success": True},
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == PaymentStatusEnum.SUCCESSFUL.value

    order_detail = await client.get(
        f"/api/v1/orders/{order_id}",
        headers=_auth_headers(token),
    )
    assert order_detail.status_code == 200
    assert order_detail.json()["status"] == OrderStatusEnum.PAID.value

    repeat_cart = await client.post(
        "/api/v1/cart/items",
        headers=_auth_headers(token),
        json={"movie_id": movie.id},
    )
    assert repeat_cart.status_code == 400


async def test_payment_decline_webhook_and_admin_refund(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    _, user_token = await _create_active_user_and_token(
        client, db_session, "webhookuser@example.com"
    )
    _, admin_token = await _create_active_user_and_token(
        client, db_session, "adminpay@example.com", role=UserGroupEnum.ADMIN
    )
    _, order_1_id = await _create_movie_and_pending_order(
        client, db_session, user_token
    )

    p1_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(user_token),
        json={"order_id": order_1_id},
    )
    assert p1_resp.status_code == 201
    p1 = p1_resp.json()

    decline_resp = await client.post(
        f"/api/v1/payments/{p1['id']}/confirm",
        headers=_auth_headers(user_token),
        json={"external_payment_id": p1["external_payment_id"], "success": False},
    )
    assert decline_resp.status_code == 400

    p1_after = await client.get(
        f"/api/v1/payments/{p1['id']}",
        headers=_auth_headers(user_token),
    )
    assert p1_after.status_code == 200
    assert p1_after.json()["status"] == PaymentStatusEnum.CANCELED.value

    canceled_order = await db_session.get(Order, order_1_id)
    assert canceled_order is not None
    canceled_order.status = OrderStatusEnum.PENDING
    await db_session.commit()

    p2_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(user_token),
        json={"order_id": order_1_id},
    )
    assert p2_resp.status_code == 201
    p2 = p2_resp.json()

    webhook_payload = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {"object": {"id": p2["external_payment_id"]}},
        }
    ).encode("utf-8")
    wh_resp = await client.post(
        "/api/v1/payments/webhook",
        content=webhook_payload,
        headers={"Content-Type": "application/json"},
    )
    assert wh_resp.status_code == 200
    assert wh_resp.json()["status"] == "marked_successful"

    forbidden_refund = await client.post(
        f"/api/v1/payments/admin/{p2['id']}/refund",
        headers=_auth_headers(user_token),
    )
    assert forbidden_refund.status_code == 403

    refund_resp = await client.post(
        f"/api/v1/payments/admin/{p2['id']}/refund",
        headers=_auth_headers(admin_token),
    )
    assert refund_resp.status_code == 200
    assert refund_resp.json()["status"] == PaymentStatusEnum.REFUNDED.value