from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.payments.models import PaymentStatusEnum
from src.payments.schemas import (
    PaymentConfirmRequest,
    PaymentCreateRequest,
    PaymentItemResponse,
    PaymentListResponse,
    PaymentResponse,
    WebhookAckResponse,
)


def test_payment_request_and_response_schemas() -> None:
    req = PaymentCreateRequest(order_id=3)
    assert req.order_id == 3

    for bad_id in (0, -2):
        with pytest.raises(ValidationError):
            PaymentCreateRequest(order_id=bad_id)

    confirm = PaymentConfirmRequest(external_payment_id="cs_test_123", success=True)
    assert confirm.external_payment_id == "cs_test_123"
    assert confirm.success is True

    with pytest.raises(ValidationError):
        PaymentConfirmRequest(external_payment_id="", success=True)

    item_resp = PaymentItemResponse(
        id=1,
        order_item_id=10,
        price_at_payment=Decimal("15.00"),
    )
    payment_resp = PaymentResponse(
        id=5,
        user_id=2,
        order_id=3,
        amount=Decimal("15.00"),
        status=PaymentStatusEnum.PENDING,
        external_payment_id="cs_test_123",
        checkout_url="https://checkout.stripe.com/pay/cs_test_123",
        created_at=datetime.now(timezone.utc),
        items=[item_resp],
    )
    assert payment_resp.status == PaymentStatusEnum.PENDING
    assert len(payment_resp.items) == 1

    list_resp = PaymentListResponse(
        items=[payment_resp],
        total=1,
        page=1,
        size=10,
    )
    assert list_resp.total == 1

    ack = WebhookAckResponse(status="marked_successful")
    assert ack.status == "marked_successful"
