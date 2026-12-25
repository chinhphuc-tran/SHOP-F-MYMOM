"""Bán hàng: lập, sửa, hủy đơn; trạng thái hóa đơn."""
from models import CartLine, User
from repositories import now

from . import validators as v
from .auth import SettingsService
from .base import BaseService
from .catalog import CatalogService

PAYMENT = {"cash": "Tiền mặt", "bank": "Chuyển khoản", "debt": "Ghi nợ"}
SALE_TYPE = {"retail": "Bán lẻ", "wholesale": "Bán sỉ"}
INVOICE = {"none": "Không xuất", "requested": "Chờ xuất", "issued": "Đã xuất", "cancelled": "Đã hủy"}


class SalesService(BaseService):
    def __init__(self, db):
        super().__init__(db)
        self.catalog = CatalogService(db)
        self.settings = SettingsService(db)

    def quote(self, lines: list[CartLine], discount=0, tax_rate: float | None = None) -> dict:
        discount = v.integer(discount or 0, "Chiết khấu")
        subtotal = sum(line.qty * line.price for line in lines)
        if discount > subtotal:
            raise v.AppError("Chiết khấu không được lớn hơn tiền hàng.")
        rate = float(self.settings.get("tax_rate")) if tax_rate is None else tax_rate
        tax = round((subtotal - discount) * rate / 100)
        return {"subtotal": subtotal, "discount": discount, "tax": tax, "total": subtotal - discount + tax}

    def save_order(self, actor: User, lines: list[CartLine], *, sale_type: str = "retail",
                   payment: str = "cash", customer_id: int | None = None, discount=0, paid=None,
                   note: str = "", order_id: int | None = None) -> int:
        """Lập đơn mới hoặc sửa đơn (order_id). Toàn bộ nằm trong một transaction."""
        if not lines:
            raise v.AppError("Đơn hàng chưa có sản phẩm.")
        if sale_type not in SALE_TYPE or payment not in PAYMENT:
            raise v.AppError("Hình thức bán hoặc phương thức thanh toán không hợp lệ.")
        lines = [CartLine(int(x.product_id), v.integer(x.qty, "Số lượng", 1, 10**7),
                          v.integer(x.price, "Đơn giá")) for x in lines]
        if sale_type == "wholesale" and not customer_id:
            raise v.AppError("Đơn bán sỉ cần chọn khách hàng (có thể bổ sung SĐT/địa chỉ sau).")
        if payment == "debt" and not customer_id:
            raise v.AppError("Ghi nợ bắt buộc phải chọn khách hàng.")
        with self.db.transaction():
            actor = self.require(actor)
            if customer_id:
                self.found(self.repo.customers, customer_id, "khách hàng")
            old, old_items, old_costs = None, [], {}
            if order_id:
                old, old_items = self._editable(order_id)
                old_costs = {i["product_id"]: i["cost"] for i in old_items}
                self._reverse(actor, old, old_items)
                self.db.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
            money = self.quote(lines, discount)
            total = money["total"]
            if payment == "debt":
                paid_now = v.integer(paid or 0, "Số tiền trả trước", 0, total)
            else:
                paid_now = total
            values = dict(sale_type=sale_type, customer_id=customer_id, payment_method=payment,
                          paid=paid_now, note=str(note or "").strip()[:300], updated_at=now(), **money)
            if old:
                self.repo.orders.update(order_id, **values)
                code = old["code"]
            else:
                code = self.repo.orders.next_code("HD")
                order_id = self.repo.orders.insert(code=code, user_id=actor.id, created_at=now(), **values)
            for line in lines:
                product = self.found(self.repo.products, line.product_id, "sản phẩm")
                if not product["active"] and line.product_id not in old_costs:
                    raise v.AppError(f"Sản phẩm '{product['name']}' đã ngừng bán.")
                cost = old_costs.get(line.product_id, product["cost_price"])
                self.catalog.move_stock(actor, line.product_id, -line.qty, "sale", order_id, code, cost)
                self.repo.order_items.insert(order_id=order_id, product_id=line.product_id,
                                             qty=line.qty, price=line.price, cost=cost)
            if paid_now:
                self.repo.cash.post(amount=paid_now, method="cash" if payment == "debt" else payment,
                                    category="sale", ref_type="order", ref_id=order_id,
                                    customer_id=customer_id, user_id=actor.id, note=code)
            if total - paid_now:
                self.repo.debt.post(amount=total - paid_now, ref_type="order", ref_id=order_id,
                                    customer_id=customer_id, user_id=actor.id, note=code)
            # Sửa đơn không được làm công nợ âm (khách đã trả nợ cho phần bị giảm).
            for cid in {customer_id, old["customer_id"] if old else None} - {None}:
                if self.repo.debt.balance(cid) < 0:
                    raise v.AppError("Không thể sửa: khách đã trả nợ nhiều hơn giá trị đơn sau khi sửa.")
            self.audit(actor, "update" if old else "create", "orders", order_id,
                       {**old, "items": old_items} if old else None,
                       {**self.repo.orders.get(order_id), "items": self.items(order_id)})
        return order_id

    def cancel_order(self, actor: User, order_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            old, items = self._editable(order_id)
            self._reverse(actor, old, items)
            if old["customer_id"] and self.repo.debt.balance(old["customer_id"]) < 0:
                raise v.AppError("Không thể hủy: khách đã trả nợ cho đơn này. Hãy lập phiếu trả hàng.")
            self.repo.orders.update(order_id, status="cancelled", updated_at=now())
            self.audit(actor, "cancel", "orders", order_id, {**old, "items": items}, {"status": "cancelled"})

    def _editable(self, order_id: int):
        order = self.found(self.repo.orders, order_id, "đơn hàng")
        if order["status"] != "active":
            raise v.AppError("Đơn đã hủy, không thể thay đổi.")
        if self.db.one("SELECT 1 AS x FROM returns WHERE order_id=?", (order_id,)):
            raise v.AppError("Đơn đã có phiếu đổi/trả, không thể sửa hoặc hủy.")
        return order, self.db.query("SELECT * FROM order_items WHERE order_id=?", (order_id,))

    def _reverse(self, actor, order: dict, items: list[dict]) -> None:
        """Ghi bút toán đảo cho kho, quỹ, công nợ."""
        oid, code = order["id"], order["code"]
        for item in items:
            self.catalog.move_stock(actor, item["product_id"], item["qty"], "sale_reverse", oid, code, item["cost"])
        for row in self.db.query("SELECT method, SUM(amount) AS s FROM cash_ledger "
                                 "WHERE ref_type='order' AND ref_id=? GROUP BY method", (str(oid),)):
            if row["s"]:
                self.repo.cash.post(amount=-row["s"], method=row["method"], category="sale", ref_type="order",
                                    ref_id=oid, customer_id=order["customer_id"], user_id=actor.id,
                                    note=f"Đảo {code}")
        for row in self.db.query("SELECT customer_id, SUM(amount) AS s FROM debt_ledger "
                                 "WHERE ref_type='order' AND ref_id=? GROUP BY customer_id", (str(oid),)):
            if row["s"]:
                self.repo.debt.post(amount=-row["s"], ref_type="order", ref_id=oid,
                                    customer_id=row["customer_id"], user_id=actor.id, note=f"Đảo {code}")

    def attach_customer(self, actor: User, order_id: int, customer_id: int) -> None:
        """Bổ sung khách cho đơn gấp đã lập (đơn đã thu đủ)."""
        with self.db.transaction():
            actor = self.require(actor)
            order = self.found(self.repo.orders, order_id, "đơn hàng")
            self.found(self.repo.customers, customer_id, "khách hàng")
            if order["customer_id"]:
                raise v.AppError("Đơn đã có khách. Hãy sửa thông tin ở mục Khách hàng.")
            self.repo.orders.update(order_id, customer_id=customer_id, updated_at=now())
            self.audit(actor, "attach_customer", "orders", order_id, {"customer_id": None},
                       {"customer_id": customer_id})

    def set_invoice(self, actor: User, order_id: int, status: str, number: str = "") -> None:
        if status not in INVOICE:
            raise v.AppError("Trạng thái hóa đơn không hợp lệ.")
        number = str(number or "").strip()[:30]
        if status == "issued" and not number:
            raise v.AppError("Nhập số hóa đơn khi chuyển sang 'Đã xuất'.")
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.orders, order_id, "đơn hàng")
            self.repo.orders.update(order_id, invoice_status=status, invoice_no=number, updated_at=now())
            self.audit(actor, "invoice", "orders", order_id,
                       {"invoice_status": old["invoice_status"], "invoice_no": old["invoice_no"]},
                       {"invoice_status": status, "invoice_no": number})

    def items(self, order_id: int) -> list[dict]:
        return self.db.query(
            "SELECT i.*, p.code, p.name, p.unit, "
            "COALESCE((SELECT SUM(qty) FROM return_items r WHERE r.order_item_id=i.id),0) AS returned "
            "FROM order_items i JOIN products p ON p.id=i.product_id WHERE order_id=? ORDER BY i.id", (order_id,))

    def get(self, order_id: int) -> dict:
        row = self.db.one(
            "SELECT o.*, c.name AS customer, c.phone, c.address, u.full_name AS seller FROM orders o "
            "LEFT JOIN customers c ON c.id=o.customer_id JOIN users u ON u.id=o.user_id WHERE o.id=?", (order_id,))
        if not row:
            raise v.AppError("Không tìm thấy đơn hàng.")
        return {**row, "items": self.items(order_id)}

    def search(self, text: str = "", limit: int = 100) -> list[dict]:
        like = f"%{v.fold(text).strip()}%"
        raw = f"%{text.strip()}%"
        return self.db.query(
            "SELECT o.*, c.name AS customer FROM orders o LEFT JOIN customers c ON c.id=o.customer_id "
            "WHERE o.code LIKE ? OR c.search_text LIKE ? OR o.created_at LIKE ? ORDER BY o.id DESC LIMIT ?",
            (raw, like, raw, limit))
