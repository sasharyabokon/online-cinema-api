from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse

from src.accounts.dependencies import get_current_user
from src.accounts.models import User
from src.accounts.router import router as accounts_router
from src.cart.router import router as cart_router
from src.core.config import settings
from src.movies.router import router as movies_router
from src.orders.router import router as orders_router
from src.payments.router import router as payments_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.include_router(accounts_router, prefix=settings.API_V1_STR)
app.include_router(movies_router, prefix=settings.API_V1_STR)
app.include_router(cart_router, prefix=settings.API_V1_STR)
app.include_router(orders_router, prefix=settings.API_V1_STR)
app.include_router(payments_router, prefix=settings.API_V1_STR)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/openapi.json", include_in_schema=False)
async def protected_openapi_schema(
    _: User = Depends(get_current_user),
) -> JSONResponse:
    schema = get_openapi(
        title=app.title,
        version="0.1.0",
        routes=app.routes,
    )
    return JSONResponse(schema)


@app.get("/docs", include_in_schema=False)
async def protected_swagger_ui(
    request: Request,
    _: User = Depends(get_current_user),
) -> HTMLResponse:
    openapi_url = f"{request.scope.get('root_path', '')}/openapi.json"
    return get_swagger_ui_html(
        openapi_url=openapi_url,
        title=f"{app.title} - Swagger UI",
    )


@app.get("/redoc", include_in_schema=False)
async def protected_redoc_ui(
    request: Request,
    _: User = Depends(get_current_user),
) -> HTMLResponse:
    openapi_url = f"{request.scope.get('root_path', '')}/openapi.json"
    return get_redoc_html(
        openapi_url=openapi_url,
        title=f"{app.title} - ReDoc",
    )
