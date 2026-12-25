"""Đổi/trả hàng: hàng tốt nhập lại kho, hàng hỏng ghi khấu hao."""
from models import CartLine, ReturnLine, User
from repositories import now

from . import validators as v
from .base import BaseService
from .sales import SalesService


class ReturnService(BaseService):
    def __init__(self, db):
        super().__init__(db)
        self.sales = SalesService(db)
        self.catalog = self.sales.catalog

    def save_return(self, actor: User, order_id: int, lines: list[ReturnLine], reason: str,
                    method: str = "cash", exchange_lines: list[CartLine] | None = None,
                    return_id: int | None = None) -> int:
        """Lập hoặc sửa phiếu. exchange_lines: hàng đổi, lập thành đơn mới cùng transaction."""
        reason = v.required(reason, "Lý do đổi/trả", 300)
        if method not in ("cash", "bank"):
            raise v.AppError("Phương thức hoàn tiền không hợp lệ.")
        if not lines:
            raise v.AppError("Chưa nhập số lượng trả.")
        if len({x.order_item_id for x in lines}) != len(lines):
            raise v.AppError("Mỗi dòng hàng chỉ nhập một lần.")
        with self.db.transaction():
            actor = self.require(actor)
            order = self.found(self.repo.orders, order_id, "đơn gốc")
            if order["status"] != "active":
                raise v.AppError("Đơn gốc đã hủy.")
            old = None
            if return_id:
                old = self.found(self.repo.returns, return_id, "phiếu đổi/trả")
                if old["order_id"] != order_id:
                    raise v.AppError("Không được đổi đơn gốc của phiếu.")
                old = {**old, "items": self.items(return_id)}
                self._reverse(actor, old, order)
            items = {i["id"]: i for i in self.sales.items(order_id)}
            refund_total, detail = 0, []
            for line in lines:
                item = items.get(line.order_item_id)
                if not item:
                    raise v.AppError("Dòng hàng không thuộc đơn gốc.")
                if line.condition not in ("sellable", "damaged"):
                    raise v.AppError("Chọn tình trạng hàng.")
                qty = v.integer(line.qty, "Số lượng trả", 1)
                left = item["qty"] - item["returned"]
                if qty > left:
                    raise v.AppError(f"'{item['name']}' chỉ còn trả được {left}.")
                # Hoàn theo tỷ lệ sau chiết khấu + thuế của đơn gốc.
                refund = round(item["price"] * qty * order["total"] / order["subtotal"]) if order["subtotal"] else 0
                refund_total += refund
                detail.append((line, item, qty, refund))
            done = self.db.scalar("SELECT COALESCE(SUM(refund_total),0) FROM returns WHERE order_id=? AND id<>?",
                                  (order_id, return_id or 0))
            excess = done + refund_total - order["total"]
            if excess > 0:  # chênh lệch làm tròn: không hoàn quá giá trị đơn
                refund_total -= excess
                line, item, qty, refund = detail[-1]
                detail[-1] = (line, item, qty, refund - excess)
            tax_refund = round(refund_total * order["tax"] / order["total"]) if order["total"] else 0
            owed = self.repo.debt.balance(order["customer_id"]) if order["customer_id"] else 0
            debt_offset = min(refund_total, max(owed, 0))  # cấn trừ nợ trước, còn lại hoàn tiền
            values = dict(reason=reason, refund_total=refund_total, debt_offset=debt_offset,
                          cash_refund=refund_total - debt_offset, tax_refund=tax_refund,
                          method=method, updated_at=now())
            if return_id:
                code = old["code"]
                self.repo.returns.update(return_id, **values)
                self.db.execute("DELETE FROM return_items WHERE return_id=?", (return_id,))
            else:
                code = self.repo.returns.next_code("TH")
                return_id = self.repo.returns.insert(code=code, order_id=order_id, user_id=actor.id,
                                                     created_at=now(), **values)
            created = self.repo.returns.get(return_id)["created_at"]
            for line, item, qty, refund in detail:
                rid = self.repo.return_items.insert(return_id=return_id, order_item_id=item["id"], qty=qty,
                                                    refund=refund, condition=line.condition)
                # Hàng luôn quay về kho trước; hàng hỏng xuất ngay sang khấu hao để sổ kho đủ vết.
                self.catalog.move_stock(actor, item["product_id"], qty, "return", return_id, code, item["cost"])
                if line.condition == "damaged":
                    self.catalog.move_stock(actor, item["product_id"], -qty, "writeoff", return_id,
                                            code, item["cost"])
                    self.repo.depreciation.insert(
                        kind="damaged", product_id=item["product_id"], qty=qty, amount=qty * item["cost"],
                        note=f"{code}: {reason}", return_item_id=rid, user_id=actor.id, at=created)
            if debt_offset:
                self.repo.debt.post(amount=-debt_offset, ref_type="return", ref_id=return_id,
                                    customer_id=order["customer_id"], user_id=actor.id, note=code)
            if values["cash_refund"]:
                self.repo.cash.post(amount=-values["cash_refund"], method=method, category="refund",
                                    ref_type="return", ref_id=return_id, customer_id=order["customer_id"],
                                    user_id=actor.id, note=code)
            if exchange_lines:
                if old and old["exchange_order_id"]:
                    raise v.AppError("Phiếu đã có đơn đổi. Hãy sửa đơn đó thay vì tạo thêm.")
                new_id = self.sales.save_order(
                    actor, exchange_lines, sale_type=order["sale_type"], payment=method,
                    customer_id=order["customer_id"], note=f"Đổi hàng từ {code}")
                self.repo.returns.update(return_id, exchange_order_id=new_id)
            self.audit(actor, "update" if old else "create", "returns", return_id, old,
                       {**self.repo.returns.get(return_id), "items": self.items(return_id)})
        return return_id

    def _reverse(self, actor, old: dict, order: dict) -> None:
        rid, code = old["id"], f"Đảo {old['code']}"
        for item in old["items"]:
            self.db.execute("DELETE FROM depreciation WHERE return_item_id=?", (item["id"],))
            if item["condition"] == "sellable":
                self.catalog.move_stock(actor, item["product_id"], -item["qty"], "return_reverse",
                                        rid, code, item["cost"])
        self.db.execute("DELETE FROM return_items WHERE return_id=?", (rid,))
        if old["debt_offset"]:
            self.repo.debt.post(amount=old["debt_offset"], ref_type="return", ref_id=rid,
                                customer_id=order["customer_id"], user_id=actor.id, note=code)
        if old["cash_refund"]:
            self.repo.cash.post(amount=old["cash_refund"], method=old["method"], category="refund",
                                ref_type="return", ref_id=rid, customer_id=order["customer_id"],
                                user_id=actor.id, note=code)

    def items(self, return_id: int) -> list[dict]:
        return self.db.query(
            "SELECT r.*, i.product_id, i.cost, i.price, p.name, p.code FROM return_items r "
            "JOIN order_items i ON i.id=r.order_item_id JOIN products p ON p.id=i.product_id "
            "WHERE return_id=?", (return_id,))

    def get(self, return_id: int) -> dict:
        row = self.db.one(
            "SELECT r.*, o.code AS order_code, x.code AS exchange_code, x.total AS exchange_total, "
            "u.full_name AS staff FROM returns r JOIN orders o ON o.id=r.order_id "
            "LEFT JOIN orders x ON x.id=r.exchange_order_id JOIN users u ON u.id=r.user_id WHERE r.id=?",
            (return_id,))
        if not row:
            raise v.AppError("Không tìm thấy phiếu đổi/trả.")
        return {**row, "items": self.items(return_id)}

    def search(self, text: str = "", limit: int = 100) -> list[dict]:
        like = f"%{text.strip()}%"
        return self.db.query(
            "SELECT r.*, o.code AS order_code FROM returns r JOIN orders o ON o.id=r.order_id "
            "WHERE r.code LIKE ? OR o.code LIKE ? OR r.reason LIKE ? ORDER BY r.id DESC LIMIT ?",
            (like, like, like, limit))
