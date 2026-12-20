from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

import sentry_sdk
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware

from app import product_images
from app.api import audit_http
from app.api.main import api_router
from app.core.config import settings
from app.static_site import SiteMount, validate_build

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    validate_build(FRONTEND_DIR, development=settings.FASTAPI_ENV == "development")
    yield


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.FASTAPI_ENV != "development":
    sentry_sdk.init(
        dsn=str(settings.SENTRY_DSN),
        enable_tracing=True,
        include_local_variables=False,
        max_request_body_size="never",
        before_send=audit_http.filter_monitoring,
        before_send_transaction=audit_http.filter_monitoring,
    )

app = FastAPI(
    lifespan=lifespan,
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    generate_unique_id_function=custom_generate_unique_id,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_HOST],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

audit_http.install(app)
app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/media/products/{image_id}.webp", tags=["products"], include_in_schema=False)
def product_image(image_id: UUID) -> FileResponse:
    path = product_images.image_path(image_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="商品图不存在。")
    return FileResponse(path, media_type="image/webp")


app.router.routes.append(SiteMount(FRONTEND_DIR))
