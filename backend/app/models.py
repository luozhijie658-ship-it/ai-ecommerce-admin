import uuid
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    EmailStr,
    StringConstraints,
    model_validator,
)
from pydantic import Field as PydanticField
from pydantic_core import MISSING
from sqlalchemy import CheckConstraint, DateTime, Enum, Index, Numeric, String
from sqlmodel import Field, Relationship, SQLModel
from sqlmodel._compat import SQLModelConfig

REQUEST_CONFIG = SQLModelConfig(extra="forbid")


def get_datetime_utc() -> datetime:
    return datetime.now(UTC)


def string_enum(enum_type: type[StrEnum]) -> Enum:
    """Keep Python enum values on reads and store lowercase VARCHARs in PostgreSQL."""
    return Enum(
        enum_type,
        native_enum=False,
        length=16,
        values_callable=lambda members: [member.value for member in members],
    )


class UserRole(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"


# Shared properties
class UserBase(SQLModel):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    role: UserRole = Field(
        default=UserRole.OPERATOR,
        sa_type=string_enum(UserRole),
        sa_column_kwargs={"server_default": UserRole.OPERATOR.value},
    )
    full_name: str | None = Field(default=None, max_length=255)


# Properties to receive via API on creation
class UserCreate(UserBase):
    model_config = REQUEST_CONFIG

    password: str = Field(min_length=8, max_length=128)


class UserUpdateMe(SQLModel):
    model_config = REQUEST_CONFIG

    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | MISSING = Field(default=MISSING, max_length=255)


# Properties to receive via API on update, all are optional
class UserUpdate(UserUpdateMe):
    is_active: bool | MISSING = MISSING
    role: UserRole | MISSING = MISSING
    password: str | MISSING = Field(default=MISSING, min_length=8, max_length=128)


class UpdatePassword(SQLModel):
    model_config = REQUEST_CONFIG

    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


# Database model, database table inferred from class name
class User(UserBase, table=True):
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'operator')", name="ck_user_role"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)


# Properties to return via API, id is always required
class UserPublic(UserBase):
    id: uuid.UUID
    role: UserRole = Field()
    created_at: datetime | None = None


class UsersPublic(SQLModel):
    data: list[UserPublic]
    count: int


# Shared properties
class ItemBase(SQLModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Properties to receive on item creation
class ItemCreate(ItemBase):
    model_config = REQUEST_CONFIG


# Properties to receive on item update
class ItemUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=255)


# Database model, database table inferred from class name
class Item(ItemBase, table=True):
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    owner_id: uuid.UUID = Field(
        foreign_key="user.id", nullable=False, ondelete="CASCADE"
    )
    owner: User | None = Relationship(back_populates="items")


# Properties to return via API, id is always required
class ItemPublic(ItemBase):
    id: uuid.UUID
    owner_id: uuid.UUID
    created_at: datetime | None = None


class ItemsPublic(SQLModel):
    data: list[ItemPublic]
    count: int


class ProductStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    LISTED = "listed"
    DELISTED = "delisted"


def validate_image_url(value: str) -> str:
    # Require an explicit authority and preserve the original URL (e.g. signed URLs).
    if not urlsplit(value).hostname or any(char.isspace() for char in value):
        raise ValueError("Expected an absolute HTTP(S) URL")
    AnyHttpUrl(value)
    return value


def validate_price_scale(value: Decimal) -> Decimal:
    # Pydantic's decimal_places constraint ignores trailing zeroes.
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise ValueError("Prices can have at most two decimal places")
    return value


ProductName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]
ProductLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
ImageUrl = Annotated[
    str, StringConstraints(max_length=2048), AfterValidator(validate_image_url)
]
Price = Annotated[
    Decimal,
    PydanticField(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False),
    AfterValidator(validate_price_scale),
]


class ProductBase(SQLModel):
    name: ProductName = Field(sa_type=String(255))
    category: ProductLabel = Field(sa_type=String(100), index=True)
    image_url: ImageUrl | None = Field(default=None, sa_type=String(2048))
    cost_price: Price = Field(sa_type=Numeric(12, 2))
    sale_price: Price = Field(sa_type=Numeric(12, 2))
    source_platform: ProductLabel = Field(sa_type=String(100), index=True)


class ProductCreate(ProductBase):
    model_config = REQUEST_CONFIG


class ProductImageRequest(SQLModel):
    model_config = REQUEST_CONFIG

    name: ProductName
    category: ProductLabel
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None
    ) = None


class ProductImageResponse(SQLModel):
    image_url: ImageUrl


class ProductUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    name: ProductName | MISSING = MISSING
    category: ProductLabel | MISSING = MISSING
    image_url: ImageUrl | None = None
    cost_price: Price | MISSING = MISSING
    sale_price: Price | MISSING = MISSING
    source_platform: ProductLabel | MISSING = MISSING

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one product field is required")
        return self


class ProductStatusUpdate(SQLModel):
    model_config = REQUEST_CONFIG

    status: ProductStatus


class Product(ProductBase, table=True):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("cost_price >= 0", name="ck_products_cost_price"),
        CheckConstraint("sale_price >= 0", name="ck_products_sale_price"),
        CheckConstraint(
            "status IN ('pending_review', 'approved', 'listed', 'delisted')",
            name="ck_products_status",
        ),
        Index("ix_products_created_at_id", "created_at", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    status: ProductStatus = Field(
        default=ProductStatus.PENDING_REVIEW,
        sa_type=string_enum(ProductStatus),
        sa_column_kwargs={"server_default": ProductStatus.PENDING_REVIEW.value},
        index=True,
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc, sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default=None, nullable=False, sa_type=DateTime(timezone=True)
    )

    def model_post_init(self, context: Any) -> None:
        if self.updated_at is None:
            # SQLModel attaches ORM instrumentation after Pydantic validation.
            self.__dict__["updated_at"] = self.created_at


class ProductPublic(ProductBase):
    id: uuid.UUID
    status: ProductStatus
    created_at: datetime
    updated_at: datetime


class ProductsPublic(SQLModel):
    data: list[ProductPublic]
    count: int


# Generic message
class Message(SQLModel):
    message: str


# JSON payload containing access token
class Token(SQLModel):
    access_token: str
    token_type: str = "bearer"


# Contents of JWT token
class TokenPayload(SQLModel):
    sub: uuid.UUID


class NewPassword(SQLModel):
    model_config = REQUEST_CONFIG

    token: str
    new_password: str = Field(min_length=8, max_length=128)
