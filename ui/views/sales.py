"""Đơn hàng và đổi/trả."""
import flet as ft

from models import CartLine, ReturnLine
from services import AppError, printing
from services.sales import INVOICE, PAYMENT, SALE_TYPE
from services.validators import integer, vnd

from ..widgets import BaseView, Field, dropdown, icon_button, row_menu, table
from .printing_ui import print_dialog, show_order


class OrderView(BaseView):
    name = "Đơn hàng"
    icon = ft.Icons.RECEIPT_LONG

    def toolbar(self):
        self.query = self.search_box("Mã đơn, khách, ngày")
        return [self.query]

    def content(self):
        rows = []
        for o in self.s.sales.search(self.query.value or ""):
            guard = lambda fn, o=o: self.ui.guard(lambda: fn(o["id"]))
            menu = []
            if o["status"] == "active":
                menu = [("Sửa đơn", ft.Icons.EDIT, guard(self.edit)),
                        ("Đổi / trả hàng", ft.Icons.ASSIGNMENT_RETURN, guard(self.make_return)),
                        ("Trạng thái hóa đơn", ft.Icons.DESCRIPTION, guard(self.invoice)),
                        ("Hủy đơn", ft.Icons.CANCEL, guard(self.cancel))]
                if not o["customer_id"]:
                    menu.append(("Bổ sung khách", ft.Icons.PERSON_ADD, guard(self.attach)))
            actions = [icon_button(ft.Icons.PRINT, "Xem / in", guard(lambda i: show_order(self.ui, i)))]
            if menu:
                actions.append(row_menu(menu))
            rows.append([o["code"], o["created_at"], o["customer"] or "Khách lẻ", SALE_TYPE[o["sale_type"]],
                         PAYMENT[o["payment_method"]], vnd(o["total"]), INVOICE[o["invoice_status"]],
                         "Hiệu lực" if o["status"] == "active" else "Đã hủy", ft.Row(actions, spacing=0)])
        return [table(["Mã", "Ngày", "Khách", "Loại", "Thanh toán", "Tổng", "Hóa đơn", "Trạng thái", "Thao tác"],
                      rows, (5,))]

    def edit(self, order_id):
        pos = self.ui.views["Bán hàng"]
        pos.load_order(self.s.sales.get(order_id))
        self.ui.go("Bán hàng")

    def make_return(self, order_id):
        return_dialog(self.ui, order_id, on_done=self.refresh)

    def invoice(self, order_id):
        order = self.s.sales.get(order_id)

        def submit(d):
            self.s.sales.set_invoice(self.user, order_id, d["status"], d["number"])
            self.done("Đã cập nhật hóa đơn.")
        self.ui.form(f"Hóa đơn đơn {order['code']}", [
            Field("status", "Trạng thái", order["invoice_status"], list(INVOICE.items())),
            Field("number", "Số hóa đơn", order["invoice_no"])], submit)

    def cancel(self, order_id):
        def go():
            self.s.sales.cancel_order(self.user, order_id)
            self.done("Đã hủy đơn, hoàn kho và đảo bút toán.")
        self.ui.confirm("Hủy đơn này?", go)

    def attach(self, order_id):
        customers = self.s.customers.search(limit=1000)

        def submit(d):
            cid = int(d["customer"] or 0)
            if not cid:
                cid = self.s.customers.save(self.user, d)
            self.s.sales.attach_customer(self.user, order_id, cid)
            self.done("Đã gắn khách vào đơn.")
        self.ui.form("Bổ sung khách cho đơn", [
            Field("customer", "Chọn khách đã có", "0",
                  [("0", "(Tạo khách mới bên dưới)")] + [(c["id"], c["name"]) for c in customers]),
            Field("name", "Tên khách mới"), Field("phone", "SĐT"), Field("address", "Địa chỉ")], submit)


def return_dialog(ui, order_id, on_done, return_id=None):
    """Lập/sửa phiếu đổi trả; nội dung được lưu nháp."""
    order = ui.s.sales.get(order_id)
    old = ui.s.returns.get(return_id) if return_id else None
    old_lines = {i["order_item_id"]: i for i in old["items"]} if old else {}
    kind = f"return_{return_id or 'new'}_{order_id}"
    saved = ui.s.drafts.load(ui.user, kind) or {}
    inputs, controls = {}, []
    snapshot = lambda: {k: c.value for k, c in inputs.items()}
    changed = lambda e: ui.autosave(kind, snapshot)

    def text(key, label, value="", **kw):
        inputs[key] = ft.TextField(label=label, value=str(saved.get(key, value)), on_change=changed, **kw)
        return inputs[key]

    def choice(key, label, options, value, **kw):
        inputs[key] = dropdown(label, options, saved.get(key, value), changed, **kw)
        return inputs[key]

    for item in order["items"]:
        prev = old_lines.get(item["id"], {})
        left = item["qty"] - item["returned"] + prev.get("qty", 0)
        controls.append(ft.Row([
            ft.Text(f"{item['name']} (đã mua {item['qty']}, trả được {left})", width=260),
            text(f"q{item['id']}", "SL trả", prev.get("qty", 0), width=90),
            choice(f"c{item['id']}", "Tình trạng", [("sellable", "Còn bán được - nhập kho"),
                   ("damaged", "Hư hỏng - khấu hao")], prev.get("condition", "sellable"), width=290)], wrap=True))
    controls.append(text("reason", "Lý do đổi/trả *", old["reason"] if old else ""))
    controls.append(choice("method", "Hoàn/thu chênh lệch bằng", [("cash", "Tiền mặt"), ("bank", "Chuyển khoản")],
                           old["method"] if old else "cash"))
    if not (old and old["exchange_order_id"]):
        products, _ = ui.s.catalog.search(limit=1000)
        options = [
            (p["id"], f"{p['code']} {p['name']} (còn {p['stock']})") for p in products]
        controls.append(ft.Row([choice("xp", "Đổi lấy hàng (trống = chỉ trả)", options, None, width=360, enable_filter=True,
                                       editable=True, menu_height=300),
                                text("xq", "SL đổi", "1", width=90)], wrap=True))

    def submit():
        data = snapshot()
        lines = []
        for item in order["items"]:
            qty = integer(data[f"q{item['id']}"] or 0, "Số lượng trả")
            if qty:
                lines.append(ReturnLine(item["id"], qty, data[f"c{item['id']}"]))
        exchange = None
        if int(data.get("xp") or 0):
            product = ui.s.catalog.repo.products.get(int(data["xp"]))
            price = product["wholesale_price" if order["sale_type"] == "wholesale" else "retail_price"]
            exchange = [CartLine(product["id"], integer(data["xq"], "Số lượng đổi", 1), price)]
        rid = ui.s.returns.save_return(ui.user, order_id, lines, data["reason"], data["method"],
                                       exchange, return_id)
        ui.drop_draft(kind)
        ui.close()
        on_done()
        ret = ui.s.returns.get(rid)
        print_dialog(ui, printing.return_document(ret, ui.s.settings), ret["code"])

    ui.dialog(f"{'Sửa' if old else 'Lập'} phiếu đổi/trả · đơn {order['code']}", controls,
              [ft.FilledButton("Lưu phiếu", on_click=ui.guard(submit))], width=680)


class ReturnView(BaseView):
    name = "Đổi / Trả"
    icon = ft.Icons.ASSIGNMENT_RETURN

    def toolbar(self):
        self.query = self.search_box("Tìm phiếu, mã đơn, lý do")
        return [self.query, self.button("Lập phiếu từ mã đơn", self.lookup, ft.Icons.ADD, True)]

    def lookup(self):
        def submit(d):
            row = self.s.sales.db.one("SELECT id FROM orders WHERE code=?", (d["code"].strip().upper(),))
            if not row:
                raise AppError("Không tìm thấy đơn gốc.")
            # Đóng form tra cứu trước rồi mới mở phiếu.
            self.ui.page.run_task(self.open_later, row["id"])
        self.ui.form("Tra cứu đơn gốc", [Field("code", "Mã đơn (VD HD000001)")], submit)

    async def open_later(self, order_id):
        return_dialog(self.ui, order_id, self.refresh)
        self.ui.page.update()

    def content(self):
        rows = []
        for r in self.s.returns.search(self.query.value or ""):
            def edit(r=r):
                return_dialog(self.ui, r["order_id"], self.refresh, r["id"])

            def show(r=r):
                ret = self.s.returns.get(r["id"])
                print_dialog(self.ui, printing.return_document(ret, self.s.settings), ret["code"])

            rows.append([r["code"], r["created_at"], r["order_code"], r["reason"], vnd(r["refund_total"]),
                         vnd(r["cash_refund"]), ft.Row([
                             icon_button(ft.Icons.EDIT, "Sửa", self.ui.guard(edit)),
                             icon_button(ft.Icons.PRINT, "Xem / in", self.ui.guard(show))], spacing=0)])
        return [table(["Số phiếu", "Ngày", "Đơn gốc", "Lý do", "Giá trị trả", "Hoàn tiền", "Thao tác"],
                      rows, (4, 5))]
