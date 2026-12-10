from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.payments.models import PaymentStatusEnum


class PaymentCreateRequest(BaseModel):
    order_id: int = Field(gt=0)


class PaymentConfirmRequest(BaseModel):
    external_payment_id: str = Field(min_length=1, max_length=255)
    success: bool = True


class PaymentResponse(BaseModel):
    id: int
    user_id: int
    order_id: int
    amount: Decimal
    status: PaymentStatusEnum
    external_payment_id: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaymentListResponse(BaseModel):
    items: list[PaymentResponse]
    total: int
    page: int
    size: int
