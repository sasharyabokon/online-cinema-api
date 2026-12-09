from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user
from src.accounts.models import User
from src.cart.schemas import (
    CartItemAddRequest,
    CartItemResponse,
    CartResponse,
)
from src.cart.service import (
    add_movie_to_cart,
    calculate_cart_totals,
    clear_cart,
    get_cart_items,
    remove_movie_from_cart,
)
from src.core.database import get_db

router = APIRouter(prefix="/cart", tags=["Cart"])


@router.get("", response_model=CartResponse)
async def get_cart_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartResponse:
    items = await get_cart_items(db, current_user.id)
    total_items, total_price = calculate_cart_totals(items)
    return CartResponse(
        items=[CartItemResponse.model_validate(item) for item in items],
        total_items=total_items,
        total_price=total_price,
    )


@router.post(
    "/items",
    response_model=CartItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_cart_item_endpoint(
    payload: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartItemResponse:
    try:
        item = await add_movie_to_cart(db, current_user.id, payload.movie_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return CartItemResponse.model_validate(item)


@router.delete(
    "/items/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_cart_item_endpoint(
    movie_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    try:
        await remove_movie_from_cart(db, current_user.id, movie_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def clear_cart_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await clear_cart(db, current_user.id)
