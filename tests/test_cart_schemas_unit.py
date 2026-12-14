from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.cart.schemas import CartItemAddRequest, CartItemResponse, CartResponse
from src.cart.service import calculate_cart_totals
from src.movies.models import Certification, Genre, Movie


def test_cart_item_add_request_validation() -> None:
    valid = CartItemAddRequest(movie_id=1)
    assert valid.movie_id == 1

    for invalid_id in (0, -5):
        with pytest.raises(ValidationError):
            CartItemAddRequest(movie_id=invalid_id)


def test_calculate_cart_totals_and_response_schema() -> None:
    pg13 = Certification(id=1, name="PG-13")
    action = Genre(id=1, name="Action")

    movie_1 = Movie(
        id=10,
        uuid=uuid4(),
        name="Inception",
        year=2010,
        time=148,
        imdb=8.8,
        votes=2500000,
        description="Dreams within dreams",
        price=Decimal("9.99"),
        certification_id=1,
        certification=pg13,
        genres=[action],
    )
    movie_2 = Movie(
        id=20,
        uuid=uuid4(),
        name="Interstellar",
        year=2014,
        time=169,
        imdb=8.7,
        votes=2000000,
        description="Space travel",
        price=Decimal("12.50"),
        certification_id=1,
        certification=pg13,
        genres=[action],
    )

    class DummyCartItem:
        def __init__(self, item_id: int, movie: Movie) -> None:
            self.id = item_id
            self.movie_id = movie.id
            self.created_at = datetime.now(timezone.utc)
            self.movie = movie

    items = [DummyCartItem(1, movie_1), DummyCartItem(2, movie_2)]
    total_items, total_price = calculate_cart_totals(items)  # type: ignore[arg-type]

    assert total_items == 2
    assert total_price == Decimal("22.49")

    cart_resp = CartResponse(
        items=[CartItemResponse.model_validate(item) for item in items],
        total_items=total_items,
        total_price=total_price,
    )
    assert len(cart_resp.items) == 2
    assert cart_resp.total_items == 2
    assert cart_resp.total_price == Decimal("22.49")
