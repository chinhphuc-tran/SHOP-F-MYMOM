"""Khách hàng và công nợ."""
from models import User
from repositories import now

from . import validators as v
from .base import BaseService


class CustomerService(BaseService):
    def save(self, actor: User, data: dict, customer_id: int | None = None) -> int:
        clean = {
            "name": v.required(data.get("name"), "Tên khách hàng", 100),
            "phone": v.phone(data.get("phone")),
            "address": str(data.get("address") or "").strip()[:200],
            "email": v.email(data.get("email")),
        }
        clean["search_text"] = v.fold(f"{clean['name']} {clean['phone']}")
        opening = v.integer(data.get("opening_debt") or 0, "Công nợ đầu kỳ") if customer_id is None else 0
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.customers, customer_id, "khách hàng") if customer_id else None
            if clean["phone"] and self.db.one("SELECT 1 AS x FROM customers WHERE phone=? AND id<>?",
                                              (clean["phone"], customer_id or 0)):
                raise v.AppError("Số điện thoại đã thuộc về khách hàng khác.")
            if old:
                self.repo.customers.update(customer_id, **clean)
            else:
                customer_id = self.repo.customers.insert(**clean, created_at=now())
                if opening:
                    self.repo.debt.post(amount=opening, ref_type="opening", ref_id=customer_id,
                                        customer_id=customer_id, user_id=actor.id, note="Công nợ đầu kỳ")
            self.audit(actor, "update" if old else "create", "customers", customer_id,
                       old, self.repo.customers.get(customer_id))
        return customer_id

    def search(self, text: str = "", only_debt: bool = False, limit: int = 100) -> list[dict]:
        where, params = ["1=1"], []
        for word in v.fold(text).split():
            where.append("c.search_text LIKE ?")
            params.append(f"%{word}%")
        having = "HAVING debt>0" if only_debt else ""
        return self.db.query(
            "SELECT c.*, COALESCE(SUM(d.amount),0) AS debt FROM customers c "
            "LEFT JOIN debt_ledger d ON d.customer_id=c.id "
            f"WHERE {' AND '.join(where)} GROUP BY c.id {having} ORDER BY debt DESC, c.name LIMIT ?",
            (*params, limit))

    def debt(self, customer_id: int) -> int:
        return self.repo.debt.balance(customer_id)

    def total_debt(self) -> int:
        return self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM debt_ledger")

    def pay_debt(self, actor: User, customer_id: int, amount, method: str = "cash", note: str = "") -> None:
        """Thu nợ (được trả từng phần)."""
        amount = v.integer(amount, "Số tiền thu", 1)
        if method not in ("cash", "bank"):
            raise v.AppError("Chọn Tiền mặt hoặc Chuyển khoản.")
        with self.db.transaction():
            actor = self.require(actor)
            customer = self.found(self.repo.customers, customer_id, "khách hàng")
            owed = self.debt(customer_id)
            if amount > owed:
                raise v.AppError(f"Khách chỉ còn nợ {v.vnd(owed)}.")
            self.repo.debt.post(amount=-amount, ref_type="payment", ref_id=customer_id,
                                customer_id=customer_id, user_id=actor.id, note=note)
            self.repo.cash.post(amount=amount, method=method, category="debt_payment", ref_type="customer",
                                ref_id=customer_id, customer_id=customer_id, user_id=actor.id,
                                note=note or f"Thu nợ {customer['name']}")
            self.audit(actor, "pay_debt", "customers", customer_id, {"debt": owed}, {"debt": owed - amount})

    def history(self, customer_id: int) -> list[dict]:
        return self.db.query("SELECT * FROM debt_ledger WHERE customer_id=? ORDER BY id DESC LIMIT 100",
                             (customer_id,))
