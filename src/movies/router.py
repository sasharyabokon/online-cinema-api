from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user, require_groups
from src.accounts.models import User, UserGroupEnum
from src.core.database import get_db
from src.movies.schemas import (
    GenreWithCountResponse,
    MovieCommentCreateRequest,
    MovieCommentResponse,
    MovieCreateRequest,
    MovieDetailResponse,
    MovieLikeRequest,
    MovieListResponse,
    MovieRatingRequest,
    MovieShortResponse,
    MovieUpdateRequest,
)
from src.movies.service import (
    add_movie_comment,
    create_movie,
    delete_movie,
    get_movie_by_id,
    list_favorite_movies,
    list_genres_with_movie_counts,
    list_movie_comments,
    list_movies,
    rate_movie,
    toggle_favorite_movie,
    toggle_movie_like,
    update_movie,
)

router = APIRouter(prefix="/movies", tags=["Movies"])


@router.get("/genres", response_model=list[GenreWithCountResponse])
async def get_genres_with_counts_endpoint(
    db: AsyncSession = Depends(get_db),
) -> list[GenreWithCountResponse]:
    genres = await list_genres_with_movie_counts(db)
    return [GenreWithCountResponse.model_validate(item) for item in genres]


@router.get("", response_model=MovieListResponse)
async def get_movies_list(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    search: str | None = Query(default=None),
    year: int | None = Query(default=None),
    genre_id: int | None = Query(default=None),
    min_imdb: float | None = Query(default=None, ge=0.0, le=10.0),
    max_imdb: float | None = Query(default=None, ge=0.0, le=10.0),
    sort_by: str = Query(
        default="id",
        pattern="^(id|price_asc|price_desc|year_desc|imdb_desc|popular_desc)$",
    ),
    db: AsyncSession = Depends(get_db),
) -> MovieListResponse:
    movies, total = await list_movies(
        db=db,
        page=page,
        size=size,
        search=search,
        year=year,
        genre_id=genre_id,
        min_imdb=min_imdb,
        max_imdb=max_imdb,
        sort_by=sort_by,
    )
    items = [MovieShortResponse.model_validate(movie) for movie in movies]
    return MovieListResponse(
        items=items,
        total=total,
        page=page,
        size=size,
    )


@router.get("/favorites", response_model=MovieListResponse)
async def get_favorite_movies_endpoint(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=10, ge=1, le=100),
    search: str | None = Query(default=None),
    year: int | None = Query(default=None),
    genre_id: int | None = Query(default=None),
    min_imdb: float | None = Query(default=None, ge=0.0, le=10.0),
    max_imdb: float | None = Query(default=None, ge=0.0, le=10.0),
    sort_by: str = Query(
        default="id",
        pattern="^(id|price_asc|price_desc|year_desc|imdb_desc|popular_desc)$",
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MovieListResponse:
    movies, total = await list_favorite_movies(
        db=db,
        user_id=current_user.id,
        page=page,
        size=size,
        search=search,
        year=year,
        genre_id=genre_id,
        min_imdb=min_imdb,
        max_imdb=max_imdb,
        sort_by=sort_by,
    )
    items = [MovieShortResponse.model_validate(movie) for movie in movies]
    return MovieListResponse(
        items=items,
        total=total,
        page=page,
        size=size,
    )


@router.get("/{movie_id}", response_model=MovieDetailResponse)
async def get_movie_detail(
    movie_id: int,
    db: AsyncSession = Depends(get_db),
) -> MovieDetailResponse:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    return MovieDetailResponse.model_validate(movie)


@router.post(
    "",
    response_model=MovieDetailResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def create_movie_endpoint(
    payload: MovieCreateRequest,
    db: AsyncSession = Depends(get_db),
) -> MovieDetailResponse:
    try:
        movie = await create_movie(db, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MovieDetailResponse.model_validate(movie)


@router.patch(
    "/{movie_id}",
    response_model=MovieDetailResponse,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def update_movie_endpoint(
    movie_id: int,
    payload: MovieUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> MovieDetailResponse:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    try:
        updated = await update_movie(db, movie, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MovieDetailResponse.model_validate(updated)


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def delete_movie_endpoint(
    movie_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    try:
        await delete_movie(db, movie)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/{movie_id}/like", status_code=status.HTTP_200_OK)
async def like_movie_endpoint(
    movie_id: int,
    payload: MovieLikeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool | None]:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    like = await toggle_movie_like(db, current_user.id, movie_id, payload.is_like)
    return {"is_like": like.is_like if like is not None else None}


@router.post("/{movie_id}/rating", status_code=status.HTTP_200_OK)
async def rate_movie_endpoint(
    movie_id: int,
    payload: MovieRatingRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    saved = await rate_movie(db, current_user.id, movie_id, payload.rating)
    return {"rating": saved.rating}


@router.get("/{movie_id}/comments", response_model=list[MovieCommentResponse])
async def get_movie_comments_endpoint(
    movie_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[MovieCommentResponse]:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    comments = await list_movie_comments(db, movie_id)
    return [MovieCommentResponse.model_validate(item) for item in comments]


@router.post(
    "/{movie_id}/comments",
    response_model=MovieCommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_movie_comment_endpoint(
    movie_id: int,
    payload: MovieCommentCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MovieCommentResponse:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    try:
        comment = await add_movie_comment(db, current_user.id, movie_id, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return MovieCommentResponse.model_validate(comment)


@router.post("/{movie_id}/favorite", status_code=status.HTTP_200_OK)
async def favorite_movie_endpoint(
    movie_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    movie = await get_movie_by_id(db, movie_id)
    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found",
        )
    is_favorite = await toggle_favorite_movie(db, current_user.id, movie_id)
    return {"is_favorite": is_favorite}
