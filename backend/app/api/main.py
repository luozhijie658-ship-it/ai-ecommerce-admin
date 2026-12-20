from fastapi import APIRouter

from app import knowledge
from app.api.routes import (
    audit_logs,
    comparison,
    dashboard,
    inventory,
    items,
    listing,
    login,
    orders,
    private,
    products,
    reviews,
    rpa,
    selection,
    support,
    users,
    utils,
)
from app.core.config import settings


def create_api_router() -> APIRouter:
    router = APIRouter()
    router.include_router(login.router)
    router.include_router(users.router)
    router.include_router(utils.router)
    router.include_router(items.router)
    router.include_router(products.router)
    router.include_router(selection.router)
    router.include_router(comparison.router)
    router.include_router(reviews.router)
    router.include_router(listing.router)
    router.include_router(rpa.router)
    router.include_router(inventory.router)
    router.include_router(orders.router)
    router.include_router(knowledge.router)
    router.include_router(support.router)
    router.include_router(dashboard.router)
    router.include_router(audit_logs.router)
    if settings.FASTAPI_ENV == "development":
        router.include_router(private.router)
    return router


api_router = create_api_router()
