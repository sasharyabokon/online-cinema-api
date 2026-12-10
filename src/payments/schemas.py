from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.payments.models import PaymentStatusEnum


class PaymentCreateRequest(BaseModel):
    order_id: int = Field(gt=0)


class PaymentConfirmRequest(BaseModel):
    external_payment_id: str = Field(min_length=1, max_length=255)
    success: bool = True


class PaymentItemResponse(BaseModel):
    id: int
    order_item_id: int
    price_at_payment: Decimal

    model_config = ConfigDict(from_attributes=True)


class PaymentResponse(BaseModel):
    id: int
    user_id: int
    order_id: int
    amount: Decimal
    status: PaymentStatusEnum
    external_payment_id: str | None
    checkout_url: str | None = None
    created_at: datetime
    items: list[PaymentItemResponse] = []

    model_config = ConfigDict(from_attributes=True)


class PaymentListResponse(BaseModel):
    items: list[PaymentResponse]
    total: int
    page: int
    size: int


class WebhookAckResponse(BaseModel):
    status: str
