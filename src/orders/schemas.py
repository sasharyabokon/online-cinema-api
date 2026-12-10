from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from src.movies.schemas import MovieShortResponse
from src.orders.models import OrderStatusEnum


class OrderItemResponse(BaseModel):
    id: int
    movie_id: int
    price_at_purchase: Decimal
    movie: MovieShortResponse

    model_config = ConfigDict(from_attributes=True)


class OrderResponse(BaseModel):
    id: int
    user_id: int
    status: OrderStatusEnum
    total_amount: Decimal
    created_at: datetime
    items: list[OrderItemResponse]

    model_config = ConfigDict(from_attributes=True)


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    page: int
    size: int
