import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import StringConstraints
from sqlalchemy import ColumnElement
from sqlmodel import Session, col, func, select

from app import inventory, product_images, reviews
from app.api.automation import PageParams
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_admin,
    get_current_user,
)
from app.audit import AuditError, append_audit, context_for
from app.listing import ensure_available
from app.models import (
    Message,
    OrderItem,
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
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/products", tags=["products"])

NEXT_STATUS = {
    ProductStatus.APPROVED: ProductStatus.LISTED,
    ProductStatus.LISTED: ProductStatus.DELISTED,
}


class ProductSearch(PageParams):
    q: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None
    ) = None
    category: ProductLabel | None = None
    source_platform: ProductLabel | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        conditions = []
        if self.q:
            conditions.append(col(Product.name).icontains(self.q, autoescape=True))
        if self.category:
            conditions.append(col(Product.category) == self.category)
        if self.source_platform:
            conditions.append(col(Product.source_platform) == self.source_platform)
        return conditions


class ProductFilters(ProductSearch):
    status: ProductStatus | None = None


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
    conditions = filters.conditions()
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
    actor = context_for(session)
    session.close()
    image_id = product_images.generate(body)
    try:
        with session.begin():
            append_audit(session, actor, "product_image.generate", image_id, {})
    except Exception:
        logger.error("Could not audit generated product image")
        try:
            product_images.image_path(image_id).unlink(missing_ok=True)
        except OSError:
            logger.error("Could not remove unaudited product image %s", image_id)
        raise AuditError() from None
    url = request.url_for("product_image", image_id=image_id)
    return ProductImageResponse(image_url=str(url))


@router.get(
    "/{id}", response_model=ProductPublic, dependencies=[Depends(get_current_user)]
)
def read_product(session: SessionDep, id: uuid.UUID) -> Product:
    return _get_product(session, id)


@router.post("/")
def create_product(
    session: SessionDep, current_user: CurrentUser, product_in: ProductCreate
) -> ProductPublic:
    product = reviews.create_product(session, product_in, current_user.id)
    return _save_product(session, product)


@router.put("/{id}")
def update_product(
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    product_in: ProductUpdate,
) -> ProductPublic:
    product = _get_product(session, id, lock=True)
    if product.status == ProductStatus.LISTED:
        raise HTTPException(status_code=409, detail="Delist the product before editing")

    ensure_available(session, product.id)
    reviews.edit_product(session, product, product_in, current_user.id)
    return _save_product(session, product)


@router.patch("/{id}/status")
def update_product_status(
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    body: ProductStatusUpdate,
) -> ProductPublic:
    decision = body.status in (ProductStatus.APPROVED, ProductStatus.REJECTED)
    if decision:
        get_current_active_admin(current_user)

    product = _get_product(session, id, lock=True)
    if decision:
        raise HTTPException(409, "请使用商品审核接口提交审核决定")
    if NEXT_STATUS.get(product.status) != body.status:
        raise HTTPException(status_code=409, detail="Invalid product status transition")
    ensure_available(session, product.id)
    reviews.change_status(
        session,
        product,
        body.status,
        "product.list" if body.status == ProductStatus.LISTED else "product.delist",
    )
    return _save_product(session, product)


@router.delete("/{id}", dependencies=[Depends(get_current_active_admin)])
def delete_product(session: SessionDep, id: uuid.UUID) -> Message:
    product = _get_product(session, id, lock=True)
    if product.status == ProductStatus.LISTED:
        raise HTTPException(
            status_code=409, detail="Delist the product before deleting"
        )
    ensure_available(session, product.id)
    history = select(OrderItem.id).where(OrderItem.product_id == id).limit(1)
    if session.exec(history).first() is not None:
        raise HTTPException(409, "商品存在订单历史，不能删除")
    inventory.resolve_before_delete(session, id)
    session.delete(product)
    session.flush()
    append_audit(session, context_for(session), "product.delete", id, {})
    session.commit()
    return Message(message="Product deleted successfully")
