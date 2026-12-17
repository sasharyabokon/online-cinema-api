from decimal import Decimal
import hashlib
import hmac
import json
import os
import time
from typing import Any
from unittest.mock import MagicMock, patch

from httpx import AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group
from src.core.config import settings
from src.movies.models import Certification, Genre, Movie
from src.orders.models import Order, OrderStatusEnum
from src.payments.models import PaymentStatusEnum
from src.payments.service import _create_stripe_checkout, refund_payment


@pytest.fixture(autouse=True)
def _stub_stripe(monkeypatch: pytest.MonkeyPatch):
    session_counter = 0
    captured_session_kwargs: list[dict[str, Any]] = []
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_mocked")

    def _fake_session_create(**kwargs: Any) -> MagicMock:
        nonlocal session_counter
        if not settings.STRIPE_SECRET_KEY:
            raise ValueError("STRIPE_SECRET_KEY is not configured")
        session_counter += 1
        captured_session_kwargs.append(kwargs)
        meta = kwargs.get("metadata") or {}
        return MagicMock(
            id=f"cs_test_{session_counter}_{meta.get('payment_id')}_{meta.get('order_id')}",
            url="https://checkout.stripe.test/pay",
        )

    fake_session_retrieve = MagicMock(
        return_value=MagicMock(payment_intent="pi_test_for_refund")
    )
    fake_refund_create = MagicMock(return_value={"id": "re_test_123"})
    fake_session_list = MagicMock()
    fake_pi_retrieve = MagicMock()

    with (
        patch("stripe.checkout.Session.create", side_effect=_fake_session_create),
        patch("stripe.checkout.Session.retrieve", side_effect=fake_session_retrieve),
        patch("stripe.Refund.create", side_effect=fake_refund_create),
        patch("stripe.checkout.Session.list", side_effect=fake_session_list),
        patch("stripe.PaymentIntent.retrieve", side_effect=fake_pi_retrieve),
    ):
        yield {
            "session_kwargs": captured_session_kwargs,
            "session_retrieve": fake_session_retrieve,
            "session_list": fake_session_list,
            "pi_retrieve": fake_pi_retrieve,
            "refund_create": fake_refund_create,
        }


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _signed_webhook_headers(payload: bytes) -> dict[str, str]:
    secret = (
        settings.STRIPE_WEBHOOK_SECRET
        or os.environ.get("STRIPE_WEBHOOK_SECRET")
        or "whsec_test_secret"
    )
    timestamp = int(time.time())
    signed_payload = f"{timestamp}.{payload.decode('utf-8')}".encode("utf-8")
    signature = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    return {
        "Content-Type": "application/json",
        "Stripe-Signature": f"t={timestamp},v1={signature}",
    }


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


async def test_checkout_requires_stripe_secret_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "")

    with pytest.raises(ValueError, match="STRIPE_SECRET_KEY"):
        _create_stripe_checkout(
            payment_id=1,
            order_id=1,
            user_id=1,
            amount=Decimal("15.00"),
        )


async def test_payment_create_confirm_and_blocks_repeat_purchase(
    client: AsyncClient,
    db_session: AsyncSession,
    _stub_stripe: dict[str, Any],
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

    last_session_kwargs = _stub_stripe["session_kwargs"][-1]
    assert last_session_kwargs["payment_intent_data"] == {
        "metadata": last_session_kwargs["metadata"]
    }
    assert last_session_kwargs["metadata"]["payment_id"] == str(payment_id)

    webhook_payload = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {"object": {"id": ext_id}},
        }
    ).encode("utf-8")

    invalid_sig_resp = await client.post(
        "/api/v1/payments/webhook",
        content=webhook_payload,
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": "t=1,v1=invalid",
        },
    )
    assert invalid_sig_resp.status_code == 400

    confirm_resp = await client.post(
        "/api/v1/payments/webhook",
        content=webhook_payload,
        headers=_signed_webhook_headers(webhook_payload),
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "marked_successful"

    payment_detail = await client.get(
        f"/api/v1/payments/{payment_id}",
        headers=_auth_headers(token),
    )
    assert payment_detail.status_code == 200
    assert payment_detail.json()["status"] == PaymentStatusEnum.SUCCESSFUL.value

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


async def test_webhook_real_payment_failed_and_charge_refunded_payloads(
    client: AsyncClient,
    db_session: AsyncSession,
    _stub_stripe: dict[str, Any],
) -> None:
    _, user_token = await _create_active_user_and_token(
        client, db_session, "stripepayload@example.com"
    )
    _, order_id = await _create_movie_and_pending_order(
        client, db_session, user_token
    )

    p1_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(user_token),
        json={"order_id": order_id},
    )
    assert p1_resp.status_code == 201
    p1 = p1_resp.json()
    pi_metadata = _stub_stripe["session_kwargs"][-1]["payment_intent_data"][
        "metadata"
    ]

    failed_payload = json.dumps(
        {
            "id": "evt_test_failed_1",
            "object": "event",
            "type": "payment_intent.payment_failed",
            "data": {
                "object": {
                    "id": "pi_test_real_987654321",
                    "object": "payment_intent",
                    "status": "requires_payment_method",
                    "latest_charge": "ch_test_real_987654321",
                    "metadata": pi_metadata,
                }
            },
        }
    ).encode("utf-8")
    failed_resp = await client.post(
        "/api/v1/payments/webhook",
        content=failed_payload,
        headers=_signed_webhook_headers(failed_payload),
    )
    assert failed_resp.status_code == 200
    assert failed_resp.json()["status"] == "marked_canceled"

    p1_after = await client.get(
        f"/api/v1/payments/{p1['id']}",
        headers=_auth_headers(user_token),
    )
    assert p1_after.status_code == 200
    assert p1_after.json()["status"] == PaymentStatusEnum.CANCELED.value

    order_row = await db_session.get(Order, order_id)
    assert order_row is not None
    order_row.status = OrderStatusEnum.PENDING
    await db_session.commit()

    p2_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(user_token),
        json={"order_id": order_id},
    )
    assert p2_resp.status_code == 201
    p2 = p2_resp.json()
    p2_pi_metadata = _stub_stripe["session_kwargs"][-1]["payment_intent_data"][
        "metadata"
    ]

    paid_payload = json.dumps(
        {
            "id": "evt_test_paid_1",
            "object": "event",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": p2["external_payment_id"],
                    "object": "checkout.session",
                    "payment_intent": "pi_test_real_paid_111",
                    "metadata": p2_pi_metadata,
                }
            },
        }
    ).encode("utf-8")
    paid_resp = await client.post(
        "/api/v1/payments/webhook",
        content=paid_payload,
        headers=_signed_webhook_headers(paid_payload),
    )
    assert paid_resp.status_code == 200
    assert paid_resp.json()["status"] == "marked_successful"

    refunded_payload = json.dumps(
        {
            "id": "evt_test_refunded_1",
            "object": "event",
            "type": "charge.refunded",
            "data": {
                "object": {
                    "id": "ch_test_real_paid_111",
                    "object": "charge",
                    "paid": True,
                    "refunded": True,
                    "payment_intent": "pi_test_real_paid_111",
                    "metadata": p2_pi_metadata,
                }
            },
        }
    ).encode("utf-8")
    refunded_resp = await client.post(
        "/api/v1/payments/webhook",
        content=refunded_payload,
        headers=_signed_webhook_headers(refunded_payload),
    )
    assert refunded_resp.status_code == 200
    assert refunded_resp.json()["status"] == "marked_refunded"

    _stub_stripe["session_list"].assert_not_called()
    _stub_stripe["pi_retrieve"].assert_not_called()


async def test_refund_not_marked_refunded_without_real_stripe_refund(
    client: AsyncClient,
    db_session: AsyncSession,
    _stub_stripe: dict[str, Any],
) -> None:
    _, user_token = await _create_active_user_and_token(
        client, db_session, "norefunduser@example.com"
    )
    _, order_id = await _create_movie_and_pending_order(
        client, db_session, user_token
    )

    create_resp = await client.post(
        "/api/v1/payments",
        headers=_auth_headers(user_token),
        json={"order_id": order_id},
    )
    assert create_resp.status_code == 201
    payment = create_resp.json()

    payload = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {"object": {"id": payment["external_payment_id"]}},
        }
    ).encode("utf-8")
    wh_resp = await client.post(
        "/api/v1/payments/webhook",
        content=payload,
        headers=_signed_webhook_headers(payload),
    )
    assert wh_resp.status_code == 200

    _stub_stripe["refund_create"].return_value = {}
    with pytest.raises(RuntimeError):
        await refund_payment(db_session, payment["id"])

    detail = await client.get(
        f"/api/v1/payments/{payment['id']}",
        headers=_auth_headers(user_token),
    )
    assert detail.status_code == 200
    assert detail.json()["status"] == PaymentStatusEnum.SUCCESSFUL.value
