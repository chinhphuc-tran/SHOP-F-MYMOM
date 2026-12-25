"""Lớp dữ liệu (domain model)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class User(ABC):
    id: int
    username: str
    full_name: str

    @property
    @abstractmethod
    def role(self) -> str: ...

    @property
    @abstractmethod
    def role_label(self) -> str: ...

    @abstractmethod
    def can(self, permission: str) -> bool: ...


class AdminUser(User):
    role = "admin"
    role_label = "Quản trị viên"

    def can(self, permission: str) -> bool:
        return True


class StaffUser(User):
    role = "staff"
    role_label = "Nhân viên"
    # Hai quyền theo đặc tả, cộng các thao tác có thể dùng để lách hai quyền đó.
    ADMIN_ONLY = frozenset({"delete_user", "view_audit", "restore_data", "manage_registration",
                            "manage_bank"})

    def can(self, permission: str) -> bool:
        return permission not in self.ADMIN_ONLY


def make_user(row) -> User:
    cls = AdminUser if row["role"] == "admin" else StaffUser
    return cls(row["id"], row["username"], row["full_name"])


@dataclass
class CartLine:
    product_id: int
    qty: int
    price: int


@dataclass
class ReturnLine:
    order_item_id: int
    qty: int
    condition: str  # "sellable" | "damaged"
