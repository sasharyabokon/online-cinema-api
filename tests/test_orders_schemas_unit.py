from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from src.movies.models import Certification, Genre, Movie
from src.orders.models import OrderStatusEnum
from src.orders.schemas import (
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
)


def test_order_schemas_validation() -> None:
    cert = Certification(id=1, name="PG-13")
    genre = Genre(id=1, name="Sci-Fi")
    movie = Movie(
        id=5,
        uuid=uuid4(),
        name="Arrival",
        year=2016,
        time=116,
        imdb=7.9,
        votes=750000,
        description="Linguist communicates with aliens",
        price=Decimal("8.99"),
        certification_id=1,
        certification=cert,
        genres=[genre],
    )

    class DummyOrderItem:
        def __init__(self) -> None:
            self.id = 101
            self.movie_id = movie.id
            self.price_at_purchase = Decimal("8.99")
            self.movie = movie

    class DummyOrder:
        def __init__(self) -> None:
            self.id = 77
            self.user_id = 12
            self.status = OrderStatusEnum.PENDING
            self.total_amount = Decimal("8.99")
            self.created_at = datetime.now(timezone.utc)
            self.items = [DummyOrderItem()]

    order_resp = OrderResponse.model_validate(DummyOrder())
    assert order_resp.id == 77
    assert order_resp.status == OrderStatusEnum.PENDING
    assert order_resp.total_amount == Decimal("8.99")
    assert len(order_resp.items) == 1
    assert isinstance(order_resp.items[0], OrderItemResponse)

    list_resp = OrderListResponse(
        items=[order_resp],
        total=1,
        page=1,
        size=10,
    )
    assert list_resp.total == 1
    assert list_resp.items[0].items[0].movie_id == 5
