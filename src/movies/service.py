import logging
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.movies.models import (
    Certification,
    Director,
    FavoriteMovie,
    Genre,
    Movie,
    MovieComment,
    MovieLike,
    MovieRating,
    Star,
    movie_genres,
)
from src.movies.schemas import (
    MovieCommentCreateRequest,
    MovieCreateRequest,
    MovieUpdateRequest,
)
from src.orders.models import OrderItem


logger = logging.getLogger(__name__)


def _movie_load_options() -> tuple[Any, ...]:
    return (
        selectinload(Movie.certification),
        selectinload(Movie.genres),
        selectinload(Movie.stars),
        selectinload(Movie.directors),
    )


def _apply_movie_filters_and_sort(
    stmt: Select[Any],
    count_stmt: Select[Any],
    search: str | None = None,
    year: int | None = None,
    genre_id: int | None = None,
    min_imdb: float | None = None,
    max_imdb: float | None = None,
    sort_by: str = "id",
) -> tuple[Select[Any], Select[Any]]:
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        search_filter = or_(
            Movie.name.ilike(pattern),
            Movie.description.ilike(pattern),
            Movie.stars.any(Star.name.ilike(pattern)),
            Movie.directors.any(Director.name.ilike(pattern)),
        )
        stmt = stmt.where(search_filter)
        count_stmt = count_stmt.where(search_filter)

    if year is not None:
        stmt = stmt.where(Movie.year == year)
        count_stmt = count_stmt.where(Movie.year == year)

    if genre_id is not None:
        stmt = stmt.where(Movie.genres.any(Genre.id == genre_id))
        count_stmt = count_stmt.where(Movie.genres.any(Genre.id == genre_id))

    if min_imdb is not None:
        stmt = stmt.where(Movie.imdb >= min_imdb)
        count_stmt = count_stmt.where(Movie.imdb >= min_imdb)

    if max_imdb is not None:
        stmt = stmt.where(Movie.imdb <= max_imdb)
        count_stmt = count_stmt.where(Movie.imdb <= max_imdb)

    sort_map: dict[str, Any] = {
        "id": Movie.id.desc(),
        "price_asc": Movie.price.asc(),
        "price_desc": Movie.price.desc(),
        "year_desc": Movie.year.desc(),
        "imdb_desc": Movie.imdb.desc(),
        "popular_desc": Movie.votes.desc(),
    }
    order_clause = sort_map.get(sort_by, Movie.id.desc())
    return stmt.order_by(order_clause), count_stmt


async def list_genres_with_movie_counts(
    db: AsyncSession,
) -> list[dict[str, Any]]:
    stmt = (
        select(
            Genre.id,
            Genre.name,
            func.count(movie_genres.c.movie_id).label("movies_count"),
        )
        .outerjoin(movie_genres, Genre.id == movie_genres.c.genre_id)
        .group_by(Genre.id, Genre.name)
        .order_by(Genre.name.asc(), Genre.id.asc())
    )
    result = await db.execute(stmt)
    return [
        {
            "id": row.id,
            "name": row.name,
            "movies_count": int(row.movies_count or 0),
        }
        for row in result.all()
    ]


async def list_movies(
    db: AsyncSession,
    page: int = 1,
    size: int = 10,
    search: str | None = None,
    year: int | None = None,
    genre_id: int | None = None,
    min_imdb: float | None = None,
    max_imdb: float | None = None,
    sort_by: str = "id",
) -> tuple[list[Movie], int]:
    stmt: Select[Any] = select(Movie).options(*_movie_load_options())
    count_stmt: Select[Any] = select(func.count(func.distinct(Movie.id)))

    stmt, count_stmt = _apply_movie_filters_and_sort(
        stmt=stmt,
        count_stmt=count_stmt,
        search=search,
        year=year,
        genre_id=genre_id,
        min_imdb=min_imdb,
        max_imdb=max_imdb,
        sort_by=sort_by,
    )
    stmt = stmt.offset((page - 1) * size).limit(size)

    total_result = await db.execute(count_stmt)
    total: int = total_result.scalar_one()

    movies_result = await db.execute(stmt)
    movies: list[Movie] = list(movies_result.scalars().unique().all())
    return movies, total


async def get_movie_by_id(db: AsyncSession, movie_id: int) -> Movie | None:
    stmt: Select[Any] = (
        select(Movie).options(*_movie_load_options()).where(Movie.id == movie_id)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def _fetch_relations(
    db: AsyncSession,
    genre_ids: list[int],
    star_ids: list[int],
    director_ids: list[int],
) -> tuple[list[Genre], list[Star], list[Director]]:
    genres: list[Genre] = []
    if genre_ids:
        genre_res = await db.execute(select(Genre).where(Genre.id.in_(genre_ids)))
        genres = list(genre_res.scalars().all())

    stars: list[Star] = []
    if star_ids:
        star_res = await db.execute(select(Star).where(Star.id.in_(star_ids)))
        stars = list(star_res.scalars().all())

    directors: list[Director] = []
    if director_ids:
        director_res = await db.execute(
            select(Director).where(Director.id.in_(director_ids))
        )
        directors = list(director_res.scalars().all())

    return genres, stars, directors


async def create_movie(db: AsyncSession, data: MovieCreateRequest) -> Movie:
    cert_res = await db.execute(
        select(Certification).where(Certification.id == data.certification_id)
    )
    if cert_res.scalar_one_or_none() is None:
        raise ValueError("Certification not found")

    genres, stars, directors = await _fetch_relations(
        db,
        data.genre_ids,
        data.star_ids,
        data.director_ids,
    )

    movie = Movie(
        name=data.name,
        year=data.year,
        time=data.time,
        imdb=data.imdb,
        votes=data.votes,
        meta_score=data.meta_score,
        gross=data.gross,
        description=data.description,
        price=data.price,
        certification_id=data.certification_id,
        genres=genres,
        stars=stars,
        directors=directors,
    )
    db.add(movie)
    await db.commit()

    created = await get_movie_by_id(db, movie.id)
    assert created is not None
    return created


async def update_movie(
    db: AsyncSession, movie: Movie, data: MovieUpdateRequest
) -> Movie:
    payload = data.model_dump(exclude_unset=True)

    if "certification_id" in payload:
        cert_res = await db.execute(
            select(Certification).where(Certification.id == payload["certification_id"])
        )
        if cert_res.scalar_one_or_none() is None:
            raise ValueError("Certification not found")

    if "genre_ids" in payload:
        genre_res = await db.execute(
            select(Genre).where(Genre.id.in_(payload.pop("genre_ids") or []))
        )
        movie.genres = list(genre_res.scalars().all())

    if "star_ids" in payload:
        star_res = await db.execute(
            select(Star).where(Star.id.in_(payload.pop("star_ids") or []))
        )
        movie.stars = list(star_res.scalars().all())

    if "director_ids" in payload:
        director_res = await db.execute(
            select(Director).where(Director.id.in_(payload.pop("director_ids") or []))
        )
        movie.directors = list(director_res.scalars().all())

    for field, value in payload.items():
        setattr(movie, field, value)

    await db.commit()
    updated = await get_movie_by_id(db, movie.id)
    assert updated is not None
    return updated


async def delete_movie(db: AsyncSession, movie: Movie) -> None:
    order_item_res = await db.execute(
        select(OrderItem.id).where(OrderItem.movie_id == movie.id).limit(1)
    )
    if order_item_res.scalar_one_or_none() is not None:
        raise ValueError("Cannot delete a movie that is referenced in orders")

    await db.delete(movie)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ValueError("Cannot delete a movie that is referenced in orders") from exc


async def toggle_movie_like(
    db: AsyncSession, user_id: int, movie_id: int, is_like: bool
) -> MovieLike | None:
    res = await db.execute(
        select(MovieLike).where(
            MovieLike.user_id == user_id,
            MovieLike.movie_id == movie_id,
        )
    )
    existing = res.scalar_one_or_none()

    if existing is not None and existing.is_like == is_like:
        await db.delete(existing)
        await db.commit()
        return None

    if existing is not None:
        existing.is_like = is_like
        await db.commit()
        await db.refresh(existing)
        return existing

    like = MovieLike(user_id=user_id, movie_id=movie_id, is_like=is_like)
    db.add(like)
    await db.commit()
    await db.refresh(like)
    return like


async def rate_movie(
    db: AsyncSession, user_id: int, movie_id: int, rating: int
) -> MovieRating:
    res = await db.execute(
        select(MovieRating).where(
            MovieRating.user_id == user_id,
            MovieRating.movie_id == movie_id,
        )
    )
    existing = res.scalar_one_or_none()

    if existing is not None:
        existing.rating = rating
        await db.commit()
        await db.refresh(existing)
        return existing

    new_rating = MovieRating(user_id=user_id, movie_id=movie_id, rating=rating)
    db.add(new_rating)
    await db.commit()
    await db.refresh(new_rating)
    return new_rating


async def add_movie_comment(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
    data: MovieCommentCreateRequest,
) -> MovieComment:
    parent_comment: MovieComment | None = None
    if data.parent_id is not None:
        parent_res = await db.execute(
            select(MovieComment).where(
                MovieComment.id == data.parent_id,
                MovieComment.movie_id == movie_id,
            )
        )
        parent_comment = parent_res.scalar_one_or_none()
        if parent_comment is None:
            raise ValueError("Parent comment not found for this movie")

    comment = MovieComment(
        user_id=user_id,
        movie_id=movie_id,
        parent_id=data.parent_id,
        content=data.content,
    )
    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    if parent_comment is not None and parent_comment.user_id != user_id:
        logger.info(
            "Notify user #%s: comment #%s received a reply (comment #%s) on movie #%s",
            parent_comment.user_id,
            parent_comment.id,
            comment.id,
            movie_id,
        )

    return comment


async def list_movie_comments(db: AsyncSession, movie_id: int) -> list[MovieComment]:
    res = await db.execute(
        select(MovieComment)
        .where(MovieComment.movie_id == movie_id)
        .order_by(MovieComment.created_at.asc())
    )
    return list(res.scalars().all())


async def toggle_favorite_movie(db: AsyncSession, user_id: int, movie_id: int) -> bool:
    res = await db.execute(
        select(FavoriteMovie).where(
            FavoriteMovie.user_id == user_id,
            FavoriteMovie.movie_id == movie_id,
        )
    )
    existing = res.scalar_one_or_none()
    if existing is not None:
        await db.delete(existing)
        await db.commit()
        return False

    fav = FavoriteMovie(user_id=user_id, movie_id=movie_id)
    db.add(fav)
    await db.commit()
    return True


async def list_favorite_movies(
    db: AsyncSession,
    user_id: int,
    page: int = 1,
    size: int = 10,
    search: str | None = None,
    year: int | None = None,
    genre_id: int | None = None,
    min_imdb: float | None = None,
    max_imdb: float | None = None,
    sort_by: str = "id",
) -> tuple[list[Movie], int]:
    base_filter = FavoriteMovie.user_id == user_id

    stmt: Select[Any] = (
        select(Movie)
        .options(*_movie_load_options())
        .join(FavoriteMovie, FavoriteMovie.movie_id == Movie.id)
        .where(base_filter)
    )
    count_stmt: Select[Any] = (
        select(func.count(func.distinct(Movie.id)))
        .join(FavoriteMovie, FavoriteMovie.movie_id == Movie.id)
        .where(base_filter)
    )

    stmt, count_stmt = _apply_movie_filters_and_sort(
        stmt=stmt,
        count_stmt=count_stmt,
        search=search,
        year=year,
        genre_id=genre_id,
        min_imdb=min_imdb,
        max_imdb=max_imdb,
        sort_by=sort_by,
    )
    stmt = stmt.offset((page - 1) * size).limit(size)

    total_result = await db.execute(count_stmt)
    total: int = total_result.scalar_one()

    movies_result = await db.execute(stmt)
    movies: list[Movie] = list(movies_result.scalars().unique().all())
    return movies, total
