from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.dependencies import get_current_user, require_groups
from src.accounts.models import User, UserGroupEnum
from src.core.database import get_db
from src.orders.models import OrderStatusEnum
from src.orders.schemas import OrderListResponse, OrderResponse
from src.orders.service import (
    cancel_order,
    create_order_from_cart,
    get_order_by_id,
    list_all_orders,
    list_user_orders,
)

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.get(
    "/admin/all",
    response_model=OrderListResponse,
    dependencies=[
        Depends(require_groups(UserGroupEnum.MODERATOR, UserGroupEnum.ADMIN))
    ],
)
async def list_all_orders_admin_endpoint(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    user_id: int | None = Query(None, gt=0),
    status_filter: OrderStatusEnum | None = Query(None, alias="status"),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> OrderListResponse:
    orders, total = await list_all_orders(
        db=db,
        page=page,
        size=size,
        user_id=user_id,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )
    return OrderListResponse(
        items=[OrderResponse.model_validate(order) for order in orders],
        total=total,
        page=page,
        size=size,
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_order_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    try:
        order = await create_order_from_cart(db, current_user.id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return OrderResponse.model_validate(order)


@router.get("", response_model=OrderListResponse)
async def list_orders_endpoint(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    status_filter: OrderStatusEnum | None = Query(None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderListResponse:
    orders, total = await list_user_orders(
        db,
        user_id=current_user.id,
        page=page,
        size=size,
        status_filter=status_filter,
    )
    return OrderListResponse(
        items=[OrderResponse.model_validate(order) for order in orders],
        total=total,
        page=page,
        size=size,
    )


@router.get("/{order_id}", response_model=OrderResponse)
async def get_order_endpoint(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    order = await get_order_by_id(db, order_id, user_id=current_user.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return OrderResponse.model_validate(order)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
async def cancel_order_endpoint(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderResponse:
    try:
        order = await cancel_order(db, order_id, user_id=current_user.id)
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
    return OrderResponse.model_validate(order)
