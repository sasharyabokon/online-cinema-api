from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import UserGroupEnum
from src.accounts.schemas import UserRegisterRequest
from src.accounts.service import register_user, set_user_group
from src.movies.models import Certification, Director, Genre, Movie, Star


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_active_user_and_token(
    client: AsyncClient,
    db_session: AsyncSession,
    email: str,
    password: str = "Password123",
    role: UserGroupEnum = UserGroupEnum.USER,
) -> tuple[int, str]:
    user = await register_user(
        db_session,
        UserRegisterRequest(email=email, password=password),
    )
    user.is_active = True
    await db_session.commit()

    if role != UserGroupEnum.USER:
        await set_user_group(db_session, user, role)

    login_resp = await client.post(
        "/api/v1/accounts/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    return user.id, login_resp.json()["access_token"]


async def _seed_catalog(
    db_session: AsyncSession,
) -> tuple[Genre, Genre, Certification, Star, Director]:
    action = Genre(name="Action")
    drama = Genre(name="Drama")
    pg13 = Certification(name="PG-13")
    star = Star(name="Leonardo DiCaprio")
    director = Director(name="Christopher Nolan")

    db_session.add_all([action, drama, pg13, star, director])
    await db_session.commit()
    await db_session.refresh(action)
    await db_session.refresh(drama)
    await db_session.refresh(pg13)
    await db_session.refresh(star)
    await db_session.refresh(director)
    return action, drama, pg13, star, director


async def test_moderator_movie_crud_and_user_forbidden(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    action, _, pg13, star, director = await _seed_catalog(db_session)
    action_id = action.id
    pg13_id = pg13.id
    star_id = star.id
    director_id = director.id

    _, user_token = await _create_active_user_and_token(
        client, db_session, "viewer@example.com", role=UserGroupEnum.USER
    )
    _, mod_token = await _create_active_user_and_token(
        client, db_session, "moderator@example.com", role=UserGroupEnum.MODERATOR
    )

    payload = {
        "name": "Inception",
        "year": 2010,
        "time": 148,
        "imdb": 8.8,
        "votes": 2500000,
        "meta_score": 74.0,
        "gross": 292.58,
        "description": "Dreams within dreams",
        "price": "9.99",
        "certification_id": pg13_id,
        "genre_ids": [action_id],
        "star_ids": [star_id],
        "director_ids": [director_id],
    }

    forbidden_create = await client.post(
        "/api/v1/movies",
        headers=_auth_headers(user_token),
        json=payload,
    )
    assert forbidden_create.status_code == 403

    create_resp = await client.post(
        "/api/v1/movies",
        headers=_auth_headers(mod_token),
        json=payload,
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    movie_id = created["id"]
    assert created["name"] == "Inception"
    assert created["genres"][0]["name"] == "Action"

    detail_resp = await client.get(f"/api/v1/movies/{movie_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["description"] == "Dreams within dreams"

    patch_resp = await client.patch(
        f"/api/v1/movies/{movie_id}",
        headers=_auth_headers(mod_token),
        json={"price": "14.99", "imdb": 9.0},
    )
    assert patch_resp.status_code == 200
    assert Decimal(patch_resp.json()["price"]) == Decimal("14.99")
    assert patch_resp.json()["imdb"] == 9.0

    delete_resp = await client.delete(
        f"/api/v1/movies/{movie_id}",
        headers=_auth_headers(mod_token),
    )
    assert delete_resp.status_code == 204

    after_delete = await client.get(f"/api/v1/movies/{movie_id}")
    assert after_delete.status_code == 404


async def test_catalog_filters_search_genres_and_user_interactions(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    action, drama, pg13, star, director = await _seed_catalog(db_session)

    m1 = Movie(
        name="Inception",
        year=2010,
        time=148,
        imdb=8.8,
        votes=2500000,
        description="Mind-bending sci-fi heist",
        price=Decimal("9.99"),
        certification_id=pg13.id,
        genres=[action],
        stars=[star],
        directors=[director],
    )
    m2 = Movie(
        name="The Departed",
        year=2006,
        time=151,
        imdb=8.5,
        votes=1400000,
        description="Undercover cop and mole in Boston",
        price=Decimal("6.99"),
        certification_id=pg13.id,
        genres=[drama],
        stars=[star],
        directors=[],
    )
    db_session.add_all([m1, m2])
    await db_session.commit()
    await db_session.refresh(m1)
    await db_session.refresh(m2)

    genres_resp = await client.get("/api/v1/movies/genres")
    assert genres_resp.status_code == 200
    genres_map = {item["name"]: item["movies_count"] for item in genres_resp.json()}
    assert genres_map["Action"] == 1
    assert genres_map["Drama"] == 1

    filter_resp = await client.get(
        "/api/v1/movies",
        params={"year": 2010, "min_imdb": 8.7, "search": "Nolan"},
    )
    assert filter_resp.status_code == 200
    data = filter_resp.json()
    assert data["total"] == 1
    assert data["items"][0]["name"] == "Inception"

    sort_resp = await client.get("/api/v1/movies", params={"sort_by": "price_asc"})
    assert sort_resp.status_code == 200
    assert [item["name"] for item in sort_resp.json()["items"]] == [
        "The Departed",
        "Inception",
    ]

    _, user_token = await _create_active_user_and_token(
        client, db_session, "fan@example.com"
    )

    like_resp = await client.post(
        f"/api/v1/movies/{m1.id}/like",
        headers=_auth_headers(user_token),
        json={"is_like": True},
    )
    assert like_resp.status_code == 200
    assert like_resp.json()["is_like"] is True

    rating_resp = await client.post(
        f"/api/v1/movies/{m1.id}/rating",
        headers=_auth_headers(user_token),
        json={"rating": 9},
    )
    assert rating_resp.status_code == 200
    assert rating_resp.json()["rating"] == 9

    comment_resp = await client.post(
        f"/api/v1/movies/{m1.id}/comments",
        headers=_auth_headers(user_token),
        json={"content": "Masterpiece"},
    )
    assert comment_resp.status_code == 201
    assert comment_resp.json()["content"] == "Masterpiece"

    fav_resp = await client.post(
        f"/api/v1/movies/{m1.id}/favorite",
        headers=_auth_headers(user_token),
    )
    assert fav_resp.status_code == 200
    assert fav_resp.json()["is_favorite"] is True

    fav_list_resp = await client.get(
        "/api/v1/movies/favorites",
        headers=_auth_headers(user_token),
    )
    assert fav_list_resp.status_code == 200
    assert fav_list_resp.json()["total"] == 1
    assert fav_list_resp.json()["items"][0]["id"] == m1.id
