import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlmodel import Session, col, func, select

from app import product_images
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_admin,
    get_current_user,
)
from app.models import (
    Message,
    Product,
    ProductCreate,
    ProductImageRequest,
    ProductImageResponse,
    ProductLabel,
    ProductPublic,
    ProductsPublic,
    ProductStatus,
    ProductStatusUpdate,
    ProductUpdate,
    UserRole,
    get_datetime_utc,
)

router = APIRouter(prefix="/products", tags=["products"])

NEXT_STATUS = {
    ProductStatus.PENDING_REVIEW: ProductStatus.APPROVED,
    ProductStatus.APPROVED: ProductStatus.LISTED,
    ProductStatus.LISTED: ProductStatus.DELISTED,
    ProductStatus.DELISTED: ProductStatus.LISTED,
}


class ProductFilters(BaseModel):
    q: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None
    ) = None
    category: ProductLabel | None = None
    source_platform: ProductLabel | None = None
    status: ProductStatus | None = None
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=100)


def _get_product(session: Session, id: uuid.UUID, *, lock: bool = False) -> Product:
    product = session.get(Product, id, with_for_update=lock, populate_existing=lock)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def _save_product(session: Session, product: Product) -> ProductPublic:
    session.add(product)
    session.flush()
    # Read the stored decimal scale and capture this write before releasing the lock.
    session.refresh(product)
    result = ProductPublic.model_validate(product)
    session.commit()
    return result


@router.get("/", dependencies=[Depends(get_current_user)])
def read_products(
    session: SessionDep, filters: Annotated[ProductFilters, Query()]
) -> ProductsPublic:
    conditions = []
    if filters.q:
        conditions.append(col(Product.name).icontains(filters.q, autoescape=True))
    if filters.category:
        conditions.append(col(Product.category) == filters.category)
    if filters.source_platform:
        conditions.append(col(Product.source_platform) == filters.source_platform)
    if filters.status:
        conditions.append(col(Product.status) == filters.status)

    count = session.exec(
        select(func.count()).select_from(Product).where(*conditions)
    ).one()
    statement = (
        select(Product)
        .where(*conditions)
        .order_by(col(Product.created_at).desc(), col(Product.id).desc())
        .offset(filters.skip)
        .limit(filters.limit)
    )
    products = session.exec(statement).all()
    return ProductsPublic(
        data=[ProductPublic.model_validate(product) for product in products],
        count=count,
    )


@router.post("/generate-image")
def generate_product_image(
    request: Request,
    body: ProductImageRequest,
    current_user: CurrentUser,
    session: SessionDep,
) -> ProductImageResponse:
    if current_user.role not in (UserRole.ADMIN, UserRole.OPERATOR):
        raise HTTPException(status_code=403, detail="没有生成商品图的权限。")
    # Release the authentication query's connection before waiting for Gemini.
    session.close()
    image_id = product_images.generate(body)
    url = request.url_for("product_image", image_id=image_id)
    return ProductImageResponse(image_url=str(url))


@router.get(
    "/{id}", response_model=ProductPublic, dependencies=[Depends(get_current_user)]
)
def read_product(session: SessionDep, id: uuid.UUID) -> Product:
    return _get_product(session, id)


@router.post("/", dependencies=[Depends(get_current_user)])
def create_product(session: SessionDep, product_in: ProductCreate) -> ProductPublic:
    product = Product.model_validate(product_in)
    return _save_product(session, product)


@router.put("/{id}", dependencies=[Depends(get_current_user)])
def update_product(
    session: SessionDep, id: uuid.UUID, product_in: ProductUpdate
) -> ProductPublic:
    product = _get_product(session, id, lock=True)
    if product.status == ProductStatus.LISTED:
        raise HTTPException(status_code=409, detail="Delist the product before editing")

    changes = product_in.model_dump(exclude_unset=True)
    if all(getattr(product, key) == value for key, value in changes.items()):
        return ProductPublic.model_validate(product)

    product.sqlmodel_update(changes)
    product.status = ProductStatus.PENDING_REVIEW
    product.updated_at = get_datetime_utc()
    return _save_product(session, product)


@router.patch("/{id}/status")
def update_product_status(
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    body: ProductStatusUpdate,
) -> ProductPublic:
    if body.status == ProductStatus.APPROVED:
        get_current_active_admin(current_user)

    product = _get_product(session, id, lock=True)
    if NEXT_STATUS[product.status] != body.status:
        raise HTTPException(status_code=409, detail="Invalid product status transition")

    product.status = body.status
    product.updated_at = get_datetime_utc()
    return _save_product(session, product)


@router.delete("/{id}", dependencies=[Depends(get_current_active_admin)])
def delete_product(session: SessionDep, id: uuid.UUID) -> Message:
    product = _get_product(session, id, lock=True)
    if product.status == ProductStatus.LISTED:
        raise HTTPException(
            status_code=409, detail="Delist the product before deleting"
        )
    session.delete(product)
    session.commit()
    return Message(message="Product deleted successfully")
