from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.movies.schemas import MovieShortResponse


class CartItemAddRequest(BaseModel):
    movie_id: int = Field(gt=0)


class CartItemResponse(BaseModel):
    id: int
    movie_id: int
    created_at: datetime
    movie: MovieShortResponse

    model_config = ConfigDict(from_attributes=True)


class CartResponse(BaseModel):
    items: list[CartItemResponse]
    total_items: int
    total_price: Decimal
