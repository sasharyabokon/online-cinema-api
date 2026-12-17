import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.models import User, UserGroup, UserGroupEnum, UserProfile
from src.accounts.security import hash_password
from src.cart.models import CartItem
from src.core.database import AsyncSessionLocal
from src.movies.models import Certification, Director, Genre, Movie, Star
from src.orders.models import Order, OrderItem, OrderStatusEnum
from src.payments.models import PaymentItem


async def _get_or_create_group(db: AsyncSession, name: UserGroupEnum) -> UserGroup:
    db_enum_value = name.name
    res = await db.execute(
        text("SELECT id, name::text AS name FROM user_groups WHERE name::text = :val"),
        {"val": db_enum_value},
    )
    row = res.mappings().first()
    if row is not None:
        return UserGroup(id=row["id"], name=name)

    insert_res = await db.execute(
        text(
            "INSERT INTO user_groups (name) VALUES (CAST(:val AS user_group_enum)) "
            "RETURNING id"
        ),
        {"val": db_enum_value},
    )
    group_id = insert_res.scalar_one()
    return UserGroup(id=group_id, name=name)


async def _get_or_create_cert(db: AsyncSession, name: str) -> Certification:
    res = await db.execute(select(Certification).where(Certification.name == name))
    cert = res.scalar_one_or_none()
    if cert is None:
        cert = Certification(name=name)
        db.add(cert)
        await db.flush()
    return cert


async def _get_or_create_genre(db: AsyncSession, name: str) -> Genre:
    res = await db.execute(select(Genre).where(Genre.name == name))
    genre = res.scalar_one_or_none()
    if genre is None:
        genre = Genre(name=name)
        db.add(genre)
        await db.flush()
    return genre


async def _get_or_create_star(db: AsyncSession, name: str) -> Star:
    res = await db.execute(select(Star).where(Star.name == name))
    star = res.scalar_one_or_none()
    if star is None:
        star = Star(name=name)
        db.add(star)
        await db.flush()
    return star


async def _get_or_create_director(db: AsyncSession, name: str) -> Director:
    res = await db.execute(select(Director).where(Director.name == name))
    director = res.scalar_one_or_none()
    if director is None:
        director = Director(name=name)
        db.add(director)
        await db.flush()
    return director


async def _get_or_create_user(
    db: AsyncSession,
    email: str,
    password: str,
    group_name: UserGroupEnum,
    first_name: str,
    last_name: str,
) -> User:
    res = await db.execute(select(User).where(User.email == email.lower()))
    user = res.scalar_one_or_none()
    if user is not None:
        return user

    group = await _get_or_create_group(db, group_name)
    user = User(
        email=email.lower(),
        hashed_password=hash_password(password),
        is_active=True,
        group_id=group.id,
    )
    db.add(user)
    await db.flush()

    profile = UserProfile(
        user_id=user.id,
        first_name=first_name,
        last_name=last_name,
    )
    db.add(profile)
    await db.flush()
    return user


async def seed() -> None:
    async with AsyncSessionLocal() as db:
        admin = await _get_or_create_user(
            db,
            "admin@cinema.local",
            "AdminPass123!",
            UserGroupEnum.ADMIN,
            "Alex",
            "Admin",
        )
        moderator = await _get_or_create_user(
            db,
            "mod@cinema.local",
            "ModPass123!",
            UserGroupEnum.MODERATOR,
            "Maya",
            "Mod",
        )
        viewer_1 = await _get_or_create_user(
            db,
            "viewer1@cinema.local",
            "UserPass123!",
            UserGroupEnum.USER,
            "Dmytro",
            "Koval",
        )
        viewer_2 = await _get_or_create_user(
            db,
            "viewer2@cinema.local",
            "UserPass123!",
            UserGroupEnum.USER,
            "Olena",
            "Bondar",
        )

        certs = {
            name: await _get_or_create_cert(db, name)
            for name in ("G", "PG", "PG-13", "R", "NC-17")
        }
        genres = {
            name: await _get_or_create_genre(db, name)
            for name in (
                "Action",
                "Sci-Fi",
                "Drama",
                "Thriller",
                "Comedy",
                "Adventure",
                "Crime",
                "Fantasy",
            )
        }
        stars = {
            name: await _get_or_create_star(db, name)
            for name in (
                "Leonardo DiCaprio",
                "Cillian Murphy",
                "Timothee Chalamet",
                "Margot Robbie",
                "Christian Bale",
                "Zendaya",
                "Ryan Gosling",
                "Florence Pugh",
            )
        }
        directors = {
            name: await _get_or_create_director(db, name)
            for name in (
                "Christopher Nolan",
                "Denis Villeneuve",
                "Greta Gerwig",
                "Martin Scorsese",
                "David Fincher",
            )
        }

        catalog_spec = [
            (
                "Inception",
                2010,
                148,
                8.8,
                2500000,
                "9.99",
                "PG-13",
                ["Action", "Sci-Fi", "Thriller"],
                ["Leonardo DiCaprio"],
                ["Christopher Nolan"],
            ),
            (
                "The Dark Knight",
                2008,
                152,
                9.0,
                2900000,
                "11.99",
                "PG-13",
                ["Action", "Crime", "Drama"],
                ["Christian Bale"],
                ["Christopher Nolan"],
            ),
            (
                "Oppenheimer",
                2023,
                180,
                8.3,
                750000,
                "14.99",
                "R",
                ["Drama"],
                ["Cillian Murphy", "Florence Pugh"],
                ["Christopher Nolan"],
            ),
            (
                "Dune: Part One",
                2021,
                155,
                8.0,
                820000,
                "12.99",
                "PG-13",
                ["Sci-Fi", "Adventure", "Drama"],
                ["Timothee Chalamet", "Zendaya"],
                ["Denis Villeneuve"],
            ),
            (
                "Dune: Part Two",
                2024,
                166,
                8.5,
                540000,
                "15.99",
                "PG-13",
                ["Sci-Fi", "Adventure", "Action"],
                ["Timothee Chalamet", "Zendaya", "Florence Pugh"],
                ["Denis Villeneuve"],
            ),
            (
                "Blade Runner 2049",
                2017,
                164,
                8.0,
                650000,
                "8.99",
                "R",
                ["Sci-Fi", "Thriller", "Drama"],
                ["Ryan Gosling"],
                ["Denis Villeneuve"],
            ),
            (
                "Arrival",
                2016,
                116,
                7.9,
                780000,
                "7.99",
                "PG-13",
                ["Sci-Fi", "Drama"],
                ["Timothee Chalamet"],
                ["Denis Villeneuve"],
            ),
            (
                "Barbie",
                2023,
                114,
                6.9,
                520000,
                "9.49",
                "PG-13",
                ["Comedy", "Adventure", "Fantasy"],
                ["Margot Robbie", "Ryan Gosling"],
                ["Greta Gerwig"],
            ),
            (
                "Little Women",
                2019,
                135,
                7.8,
                240000,
                "8.49",
                "PG",
                ["Drama"],
                ["Timothee Chalamet", "Florence Pugh"],
                ["Greta Gerwig"],
            ),
            (
                "The Wolf of Wall Street",
                2013,
                180,
                8.2,
                1600000,
                "9.99",
                "R",
                ["Comedy", "Crime", "Drama"],
                ["Leonardo DiCaprio", "Margot Robbie"],
                ["Martin Scorsese"],
            ),
            (
                "The Departed",
                2006,
                151,
                8.5,
                1450000,
                "8.99",
                "R",
                ["Crime", "Drama", "Thriller"],
                ["Leonardo DiCaprio"],
                ["Martin Scorsese"],
            ),
            (
                "Fight Club",
                1999,
                139,
                8.8,
                2300000,
                "7.99",
                "R",
                ["Drama", "Thriller"],
                ["Christian Bale"],
                ["David Fincher"],
            ),
            (
                "Se7en",
                1995,
                127,
                8.6,
                1850000,
                "7.49",
                "R",
                ["Crime", "Drama", "Thriller"],
                ["Christian Bale"],
                ["David Fincher"],
            ),
            (
                "Gone Girl",
                2014,
                149,
                8.1,
                1050000,
                "8.99",
                "R",
                ["Drama", "Thriller"],
                ["Christian Bale"],
                ["David Fincher"],
            ),
            (
                "The Social Network",
                2010,
                120,
                7.8,
                790000,
                "6.99",
                "PG-13",
                ["Drama"],
                ["Margot Robbie"],
                ["David Fincher"],
            ),
            (
                "Once Upon a Time in Hollywood",
                2019,
                161,
                7.6,
                860000,
                "10.99",
                "R",
                ["Comedy", "Drama"],
                ["Leonardo DiCaprio", "Margot Robbie"],
                ["Martin Scorsese"],
            ),
        ]

        created_movies: list[Movie] = []
        for idx, (
            name,
            year,
            duration,
            imdb,
            votes,
            price,
            cert_name,
            genre_names,
            star_names,
            director_names,
        ) in enumerate(catalog_spec, start=1):
            existing_res = await db.execute(select(Movie).where(Movie.name == name))
            movie = existing_res.scalar_one_or_none()
            if movie is None:
                movie = Movie(
                    uuid=uuid4(),
                    name=name,
                    year=year,
                    time=duration,
                    imdb=imdb,
                    votes=votes,
                    description=f"Seeded catalog entry #{idx}: {name} ({year})",
                    price=Decimal(price),
                    certification_id=certs[cert_name].id,
                    genres=[genres[g] for g in genre_names],
                    stars=[stars[s] for s in star_names],
                    directors=[directors[d] for d in director_names],
                )
                db.add(movie)
                await db.flush()
            created_movies.append(movie)

        cart_res = await db.execute(
            select(CartItem).where(CartItem.user_id == viewer_2.id)
        )
        if cart_res.scalar_one_or_none() is None and len(created_movies) >= 4:
            db.add(CartItem(user_id=viewer_2.id, movie_id=created_movies[3].id))

        order_res = await db.execute(
            select(Order).where(Order.user_id == viewer_1.id)
        )
        if order_res.scalar_one_or_none() is None and len(created_movies) >= 2:
            m1, m2 = created_movies[0], created_movies[1]
            total = m1.price + m2.price
            order = Order(
                user_id=viewer_1.id,
                status=OrderStatusEnum.PAID,
                total_amount=total,
            )
            db.add(order)
            await db.flush()

            oi1 = OrderItem(
                order_id=order.id,
                movie_id=m1.id,
                price_at_purchase=m1.price,
            )
            oi2 = OrderItem(
                order_id=order.id,
                movie_id=m2.id,
                price_at_purchase=m2.price,
            )
            db.add_all([oi1, oi2])
            await db.flush()

            payment_insert = await db.execute(
                text(
                    "INSERT INTO payments "
                    "(user_id, order_id, amount, status, external_payment_id) "
                    "VALUES (:user_id, :order_id, :amount, "
                    "CAST(:status AS payment_status_enum), :ext_id) "
                    "RETURNING id"
                ),
                {
                    "user_id": viewer_1.id,
                    "order_id": order.id,
                    "amount": total,
                    "status": "SUCCEEDED",
                    "ext_id": f"cs_seed_{order.id}",
                },
            )
            payment_id = payment_insert.scalar_one()

            db.add_all(
                [
                    PaymentItem(
                        payment_id=payment_id,
                        order_item_id=oi1.id,
                        price_at_payment=oi1.price_at_purchase,
                    ),
                    PaymentItem(
                        payment_id=payment_id,
                        order_item_id=oi2.id,
                        price_at_payment=oi2.price_at_purchase,
                    ),
                ]
            )

        await db.commit()
        print(
            f"Seed completed: {len(created_movies)} movies, "
            f"users=({admin.email}, {moderator.email}, "
            f"{viewer_1.email}, {viewer_2.email})"
        )


if __name__ == "__main__":
    asyncio.run(seed())
