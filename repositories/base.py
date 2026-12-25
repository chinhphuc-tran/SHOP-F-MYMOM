"""Repository cơ sở và các sổ cái (đa hình qua lớp trừu tượng Ledger)."""
from abc import ABC, abstractmethod
from datetime import datetime

from .database import Database


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Repository:
    """CRUD chung. Tên bảng/cột chỉ lấy từ mã nguồn, giá trị luôn truyền qua tham số."""

    def __init__(self, db: Database, table: str):
        self.db, self.table = db, table

    def get(self, row_id: int) -> dict | None:
        return self.db.one(f"SELECT * FROM {self.table} WHERE id=?", (row_id,))

    def insert(self, **values) -> int:
        cols = ",".join(values)
        marks = ",".join("?" * len(values))
        return self.db.execute(f"INSERT INTO {self.table}({cols}) VALUES({marks})", tuple(values.values()))

    def update(self, row_id: int, **values) -> None:
        sets = ",".join(f"{c}=?" for c in values)
        self.db.execute(f"UPDATE {self.table} SET {sets} WHERE id=?", (*values.values(), row_id))

    def delete(self, row_id: int) -> None:
        self.db.execute(f"DELETE FROM {self.table} WHERE id=?", (row_id,))

    def all(self, order: str = "id") -> list[dict]:
        return self.db.query(f"SELECT * FROM {self.table} ORDER BY {order}")

    def next_code(self, prefix: str) -> str:
        """Sinh mã kế tiếp. Phải gọi bên trong transaction."""
        start = len(prefix) + 1
        last = self.db.scalar(
            f"SELECT MAX(CAST(SUBSTR(code,{start}) AS INTEGER)) FROM {self.table} WHERE code LIKE ?",
            (prefix + "%",))
        return f"{prefix}{(last or 0) + 1:06d}"


class Ledger(Repository, ABC):
    """Sổ cái chỉ ghi thêm: sai thì ghi bút toán đảo, không sửa/xóa."""

    @abstractmethod
    def balance(self, key) -> int: ...

    def post(self, *, amount: int, ref_type: str, ref_id, user_id: int, note: str = "", **extra) -> int:
        return self.insert(amount=amount, ref_type=ref_type, ref_id=str(ref_id), user_id=user_id,
                           note=note, at=now(), **extra)


class StockLedger(Ledger):
    def __init__(self, db):
        super().__init__(db, "stock_ledger")

    def balance(self, product_id) -> int:
        return self.db.scalar("SELECT stock FROM products WHERE id=?", (product_id,)) or 0


class CashLedger(Ledger):
    def __init__(self, db):
        super().__init__(db, "cash_ledger")

    def balance(self, method=None) -> int:
        if method:
            return self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM cash_ledger WHERE method=?", (method,))
        return self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM cash_ledger")


class DebtLedger(Ledger):
    def __init__(self, db):
        super().__init__(db, "debt_ledger")

    def balance(self, customer_id) -> int:
        return self.db.scalar(
            "SELECT COALESCE(SUM(amount),0) FROM debt_ledger WHERE customer_id=?", (customer_id,))
