"""接口出入参模型（Pydantic）。"""
from typing import Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    total: int
    page: int
    page_size: int
    items: List[T]


# ---------- 认证 ----------
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=100)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=100)
    new_password: str = Field(min_length=6, max_length=100)


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(min_length=6, max_length=100)
    display_name: str = Field(min_length=1, max_length=50)
    role: Literal["admin", "staff"] = "staff"


class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    password: Optional[str] = Field(default=None, min_length=6, max_length=100)
    role: Optional[Literal["admin", "staff"]] = None
    is_active: Optional[bool] = None


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    created_at: str


class TokenResponse(BaseModel):
    token: str
    user: UserOut


# ---------- 商品与分类 ----------
class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=30)

    @field_validator("name", mode="before")
    def strip_name(cls, value):
        return value.strip() if isinstance(value, str) else value


class CategoryOut(BaseModel):
    id: int
    name: str
    product_count: int


class ProductBase(BaseModel):
    sku: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=100)
    category_id: int
    unit: str = Field(default="件", min_length=1, max_length=10)
    cost_price: float = Field(ge=0)
    sale_price: float = Field(ge=0)
    safety_stock: int = Field(default=0, ge=0)

    @field_validator("sku", "name", "unit", mode="before")
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ProductOut(ProductBase):
    id: int
    stock: int
    is_active: bool
    category_name: str
    is_low_stock: bool
    updated_at: str


# ---------- 出入库 ----------
class MovementCreate(BaseModel):
    product_id: int
    type: Literal["IN", "OUT"]
    quantity: int = Field(gt=0, le=1_000_000)
    # 不填时：入库默认取采购价，出库默认取销售价
    unit_price: Optional[float] = Field(default=None, ge=0)
    remark: str = Field(default="", max_length=200)


class MovementOut(BaseModel):
    id: int
    product_id: int
    sku: str
    product_name: str
    type: str
    quantity: int
    unit_price: float
    amount: float
    stock_before: int
    stock_after: int
    operator: str
    remark: str
    created_at: str


# ---------- 仪表盘 ----------
class DashboardSummary(BaseModel):
    sku_count: int
    total_quantity: int
    stock_value: float
    low_stock_count: int
    in_today: int
    out_today: int


class TrendPoint(BaseModel):
    date: str
    in_qty: int
    out_qty: int


class CategoryShare(BaseModel):
    category: str
    quantity: int
    value: float


# ---------- 日志 ----------
class LogOut(BaseModel):
    id: int
    operator: str
    action: str
    detail: str
    ip: str
    created_at: str
