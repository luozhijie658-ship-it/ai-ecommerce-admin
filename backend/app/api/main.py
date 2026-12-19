from fastapi import APIRouter

from app.api.routes import items, login, private, products, users, utils
from app.core.config import settings


def create_api_router() -> APIRouter:
    router = APIRouter()
    router.include_router(login.router)
    router.include_router(users.router)
    router.include_router(utils.router)
    router.include_router(items.router)
    router.include_router(products.router)
    if settings.FASTAPI_ENV == "development":
        router.include_router(private.router)
    return router


api_router = create_api_router()
