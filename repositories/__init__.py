from .base import CashLedger, DebtLedger, Ledger, Repository, StockLedger, now
from .database import Database, SqliteDatabase


class Repositories:
    """Gom toàn bộ repository dùng chung một kết nối."""

    def __init__(self, db: Database):
        for name in ("users", "categories", "products", "customers", "orders", "order_items",
                     "returns", "return_items", "assets", "depreciation", "attachments", "shifts",
                     "audit_log"):
            setattr(self, name, Repository(db, name))
        self.stock = StockLedger(db)
        self.cash = CashLedger(db)
        self.debt = DebtLedger(db)


__all__ = ["Database", "SqliteDatabase", "Repository", "Ledger", "Repositories", "now"]
