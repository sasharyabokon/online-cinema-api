from fastapi import FastAPI

from src.core.config import settings

app = FastAPI(title=settings.PROJECT_NAME)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}