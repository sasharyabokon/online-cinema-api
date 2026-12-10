from fastapi import FastAPI

from src.accounts.router import router as accounts_router
from src.cart.router import router as cart_router
from src.core.config import settings
from src.movies.router import router as movies_router
from src.orders.router import router as orders_router
from src.payments.router import router as payments_router

app = FastAPI(title=settings.PROJECT_NAME)

app.include_router(accounts_router, prefix=settings.API_V1_STR)
app.include_router(movies_router, prefix=settings.API_V1_STR)
app.include_router(cart_router, prefix=settings.API_V1_STR)
app.include_router(orders_router, prefix=settings.API_V1_STR)
app.include_router(payments_router, prefix=settings.API_V1_STR)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
