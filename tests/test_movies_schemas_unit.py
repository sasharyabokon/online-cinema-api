from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.movies.schemas import (
    MovieCommentCreateRequest,
    MovieCreateRequest,
    MovieLikeRequest,
    MovieRatingRequest,
    MovieUpdateRequest,
)


def test_movie_create_and_update_schemas() -> None:
    valid = MovieCreateRequest(
        name="Inception",
        year=2010,
        time=148,
        imdb=8.8,
        votes=2500000,
        meta_score=74.0,
        gross=292.58,
        description="A thief who steals corporate secrets through dream-sharing.",
        price=Decimal("9.99"),
        certification_id=1,
        genre_ids=[1, 2],
        star_ids=[1],
        director_ids=[1],
    )
    assert valid.name == "Inception"
    assert valid.price == Decimal("9.99")

    # Невалідний IMDb (> 10.0)
    with pytest.raises(ValidationError):
        MovieCreateRequest(
            name="Bad IMDb",
            year=2020,
            time=100,
            imdb=10.5,
            votes=100,
            description="Test",
            price=Decimal("5.00"),
            certification_id=1,
        )

    # Невалідна тривалість (<= 0)
    with pytest.raises(ValidationError):
        MovieCreateRequest(
            name="Zero Time",
            year=2020,
            time=0,
            imdb=7.0,
            votes=100,
            description="Test",
            price=Decimal("5.00"),
            certification_id=1,
        )

    # Невалідна від'ємна ціна
    with pytest.raises(ValidationError):
        MovieCreateRequest(
            name="Negative Price",
            year=2020,
            time=90,
            imdb=7.0,
            votes=100,
            description="Test",
            price=Decimal("-1.00"),
            certification_id=1,
        )

    patch_req = MovieUpdateRequest(price=Decimal("12.50"), imdb=9.0)
    assert patch_req.price == Decimal("12.50")


def test_rating_like_and_comment_schemas() -> None:
    rating = MovieRatingRequest(rating=10)
    assert rating.rating == 10

    with pytest.raises(ValidationError):
        MovieRatingRequest(rating=0)

    with pytest.raises(ValidationError):
        MovieRatingRequest(rating=11)

    like = MovieLikeRequest(is_like=True)
    assert like.is_like is True

    comment = MovieCommentCreateRequest(content="Great movie", parent_id=5)
    assert comment.parent_id == 5

    with pytest.raises(ValidationError):
        MovieCommentCreateRequest(content="")
