from datetime import datetime
from decimal import Decimal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class GenreResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class GenreWithCountResponse(GenreResponse):
    movies_count: int = 0


class StarResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class DirectorResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class CertificationResponse(BaseModel):
    id: int
    name: str

    model_config = ConfigDict(from_attributes=True)


class MovieCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=250)
    year: int = Field(ge=1888, le=2100)
    time: int = Field(gt=0)
    imdb: float = Field(ge=0.0, le=10.0)
    votes: int = Field(ge=0)
    meta_score: float | None = Field(default=None, ge=0.0, le=100.0)
    gross: float | None = Field(default=None, ge=0.0)
    description: str = Field(min_length=1)
    price: Decimal = Field(ge=Decimal("0.00"))
    certification_id: int
    genre_ids: list[int] = Field(default_factory=list)
    star_ids: list[int] = Field(default_factory=list)
    director_ids: list[int] = Field(default_factory=list)


class MovieUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=250)
    year: int | None = Field(default=None, ge=1888, le=2100)
    time: int | None = Field(default=None, gt=0)
    imdb: float | None = Field(default=None, ge=0.0, le=10.0)
    votes: int | None = Field(default=None, ge=0)
    meta_score: float | None = Field(default=None, ge=0.0, le=100.0)
    gross: float | None = Field(default=None, ge=0.0)
    description: str | None = Field(default=None, min_length=1)
    price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    certification_id: int | None = None
    genre_ids: list[int] | None = None
    star_ids: list[int] | None = None
    director_ids: list[int] | None = None


class MovieShortResponse(BaseModel):
    id: int
    uuid: uuid.UUID
    name: str
    year: int
    time: int
    imdb: float
    price: Decimal
    certification: CertificationResponse
    genres: list[GenreResponse]

    model_config = ConfigDict(from_attributes=True)


class MovieDetailResponse(MovieShortResponse):
    votes: int
    meta_score: float | None = None
    gross: float | None = None
    description: str
    stars: list[StarResponse]
    directors: list[DirectorResponse]

    model_config = ConfigDict(from_attributes=True)


class MovieListResponse(BaseModel):
    items: list[MovieShortResponse]
    total: int
    page: int
    size: int


class MovieLikeRequest(BaseModel):
    is_like: bool


class MovieRatingRequest(BaseModel):
    rating: int = Field(ge=1, le=10)


class MovieCommentCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    parent_id: int | None = None


class MovieCommentResponse(BaseModel):
    id: int
    user_id: int
    movie_id: int
    parent_id: int | None = None
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
