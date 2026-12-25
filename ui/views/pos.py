"""Màn hình bán hàng: chạm sản phẩm để thêm vào giỏ, thanh toán một lần."""
from datetime import datetime

import flet as ft

from models import CartLine
from services import AppError, vietqr
from services.sales import PAYMENT, SALE_TYPE
from services.validators import integer, vnd

from ..widgets import BaseView, CategoryFilter, Field, dropdown, icon_button, segmented, title
from .printing_ui import show_order

CART_WIDTH = 370
GRID_LIMIT = 120


class PosView(BaseView):
    name = "Bán hàng"
    icon = ft.Icons.POINT_OF_SALE
    DRAFT = "pos"

    def __init__(self, ui):
        super().__init__(ui)
        self.state = self.empty()
        self.state.update(self.s.drafts.load(self.user, self.DRAFT) or {})
        self.showing_cart = False  # chỉ dùng trên màn hình hẹp
        self.checkout_box = None
        self.filter = CategoryFilter(ui, self.search, expand=True)

    @staticmethod
    def empty():
        return {"lines": [], "sale_type": "retail", "payment": "cash", "customer_id": "0",
                "discount": "0", "paid": "0", "note": "", "order_id": None}

    def load_order(self, order: dict):
        """Đưa một đơn cũ vào giỏ để sửa."""
        self.state = {
            "lines": [{"product_id": i["product_id"], "name": i["name"], "qty": str(i["qty"]),
                       "price": str(i["price"])} for i in order["items"]],
            "sale_type": order["sale_type"], "payment": order["payment_method"],
            "customer_id": str(order["customer_id"] or 0), "discount": str(order["discount"]),
            "paid": str(order["paid"]), "note": order["note"], "order_id": order["id"]}
        self.showing_cart = True
        self.s.drafts.save(self.user, self.DRAFT, self.state)

    def save_draft(self):
        self.ui.autosave(self.DRAFT, lambda: self.state)

    # ----- Dữ liệu giỏ -----
    def price_of(self, product) -> int:
        return product["wholesale_price" if self.state["sale_type"] == "wholesale" else "retail_price"]

    def qty_of(self, line) -> int:
        text = str(line["qty"]).strip()
        return int(text) if text.isdigit() else 0

    def cart(self) -> list[CartLine]:
        return [CartLine(x["product_id"], integer(x["qty"], f"Số lượng {x['name']}", 1),
                         integer(x["price"], f"Đơn giá {x['name']}")) for x in self.state["lines"]]

    def money(self) -> dict:
        return self.s.sales.quote(self.cart(), self.state["discount"] or 0)

    def add(self, product, step: int = 1):
        for line in self.state["lines"]:
            if line["product_id"] == product["id"]:
                line["qty"] = str(self.qty_of(line) + step)
                break
        else:
            self.state["lines"].append({"product_id": product["id"], "name": product["name"],
                                        "qty": "1", "price": str(self.price_of(product))})
        self.changed()

    def step(self, line, delta: int):
        qty = self.qty_of(line) + delta
        if qty <= 0:
            self.state["lines"].remove(line)
        else:
            line["qty"] = str(qty)
        self.changed()

    def remove(self, line):
        self.state["lines"].remove(line)
        self.changed()

    def set_sale_type(self, value):
        self.state["sale_type"] = value
        for line in self.state["lines"]:
            product = self.s.catalog.repo.products.get(line["product_id"])
            if product:
                line["price"] = str(self.price_of(product))
        self.changed()

    def changed(self):
        """Vẽ lại giỏ và lưới mà không dựng lại cả trang (giữ vị trí cuộn)."""
        self.save_draft()
        self.render_grid()
        self.render_cart()
        self.ui.page.update()

    # ----- Giao diện -----
    def content(self):
        return []

    def refresh(self):
        self.render_grid()
        self.render_cart()
        self.ui.page.update()

    def build(self) -> ft.Control:
        self.query = ft.TextField(hint_text="Tìm tên hoặc mã hàng, Enter để thêm", prefix_icon=ft.Icons.SEARCH,
                                  dense=True, on_change=self.ui.guard(self.search),
                                  on_submit=self.ui.guard(self.add_first))
        self.filter.reload()
        self.grid = ft.GridView(expand=True, max_extent=170, child_aspect_ratio=1.15, spacing=8, run_spacing=8)
        self.cart_list = ft.ListView(expand=True, spacing=6)
        self.footer = ft.Column(spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.bottom_bar = ft.Container()
        narrow = self.ui.narrow
        sale_type = segmented(SALE_TYPE.items(), self.state["sale_type"], self.ui.guard_value(self.set_sale_type))

        products = ft.Column([ft.Row([ft.Container(self.query, expand=True)]),
                              ft.Row([self.filter.supplier, self.filter.group], spacing=8), self.grid],
                             expand=True, spacing=8)
        cart_head = ft.Row([
            *([icon_button(ft.Icons.ARROW_BACK, "Chọn thêm hàng", self.ui.guard(lambda: self.toggle_cart(False)))]
              if narrow else []),
            ft.Text("Giỏ hàng", size=18, weight=ft.FontWeight.BOLD, expand=True),
            icon_button(ft.Icons.DELETE_SWEEP, "Bỏ cả giỏ", self.ui.guard(self.ask_clear))])
        cart = ft.Column([cart_head, sale_type, self.cart_list, self.footer], expand=True, spacing=8)
        self.render_grid()
        self.render_cart()

        head = ft.Row([title(self.name)])
        if not narrow:
            return ft.Column([head, ft.Row([
                products, ft.VerticalDivider(width=1), ft.Container(cart, width=CART_WIDTH)],
                expand=True, spacing=12, vertical_alignment=ft.CrossAxisAlignment.STRETCH)], expand=True)
        if self.showing_cart:
            return cart
        return ft.Column([head, products, self.bottom_bar], expand=True, spacing=8)

    def toggle_cart(self, show: bool):
        self.showing_cart = show
        self.ui.go(self.name)

    def found(self):
        rows, total = self.s.catalog.search(self.query.value or "", self.filter.value,
                                            limit=GRID_LIMIT)
        return rows, total

    def search(self):
        self.render_grid()
        self.ui.page.update()

    def add_first(self):
        rows, _ = self.found()
        text = (self.query.value or "").strip().upper()
        match = next((p for p in rows if p["code"] == text), rows[0] if rows and text else None)
        if not match or not match["stock"]:
            raise AppError("Không có hàng phù hợp còn trong kho.")
        self.query.value = ""
        self.add(match)

    def render_grid(self):
        in_cart = {x["product_id"]: self.qty_of(x) for x in self.state["lines"]}
        rows, total = self.found()
        tiles = []
        for p in rows:
            qty, out = in_cart.get(p["id"]), p["stock"] == 0
            stock = "HẾT HÀNG" if out else f"Còn {p['stock']} {p['unit']}"
            badge = [ft.Container(ft.Text(f"×{qty}", size=12, color=ft.Colors.ON_PRIMARY, weight=ft.FontWeight.BOLD),
                                  bgcolor=ft.Colors.PRIMARY, border_radius=10,
                                  padding=ft.Padding.symmetric(horizontal=6))] if qty else []
            body = ft.Column([
                ft.Text(p["name"], max_lines=2, overflow=ft.TextOverflow.ELLIPSIS, weight=ft.FontWeight.W_600,
                        size=13),
                ft.Container(expand=True),
                ft.Text(vnd(self.price_of(p)), size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.PRIMARY),
                ft.Row([ft.Text(stock, size=11, expand=True, max_lines=1,
                                color=ft.Colors.ERROR if p["stock"] <= p["min_stock"] else None), *badge])],
                spacing=2)
            tiles.append(ft.Container(
                body, padding=10, border_radius=12, ink=not out, opacity=0.45 if out else 1,
                bgcolor=ft.Colors.PRIMARY_CONTAINER if qty else ft.Colors.SURFACE_CONTAINER,
                border=ft.Border.all(2, ft.Colors.PRIMARY if qty else ft.Colors.TRANSPARENT),
                on_click=None if out else self.ui.guard(lambda p=p: self.add(p))))
        if total > len(rows):
            tiles.append(ft.Container(ft.Text(f"Còn {total - len(rows)} mặt hàng, hãy tìm hoặc lọc nhóm.",
                                              size=12), padding=10))
        self.grid.controls = tiles or [ft.Text("Không tìm thấy hàng.", italic=True)]

    def line_card(self, line):
        total = ft.Text("", weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.RIGHT, expand=True)

        def show_total():
            price = str(line["price"]).replace(".", "").replace(",", "")
            total.value = vnd(self.qty_of(line) * int(price)) if price.isdigit() else "?"

        def typed(key):
            def handler(e):
                line[key] = e.control.value
                show_total()
                self.save_draft()
                self.render_footer()
                self.ui.page.update()
            return handler

        show_total()
        return ft.Container(ft.Column([
            ft.Row([ft.Text(line["name"], expand=True, weight=ft.FontWeight.W_600),
                    icon_button(ft.Icons.CLOSE, "Bỏ món này", self.ui.guard(lambda: self.remove(line)))]),
            ft.Row([
                icon_button(ft.Icons.REMOVE_CIRCLE_OUTLINE, "Bớt 1", self.ui.guard(lambda: self.step(line, -1))),
                ft.TextField(value=str(line["qty"]), width=62, dense=True, text_align=ft.TextAlign.CENTER,
                             keyboard_type=ft.KeyboardType.NUMBER, on_change=typed("qty")),
                icon_button(ft.Icons.ADD_CIRCLE_OUTLINE, "Thêm 1", self.ui.guard(lambda: self.step(line, 1))),
                ft.TextField(value=str(line["price"]), label="Giá", width=100, dense=True,
                             keyboard_type=ft.KeyboardType.NUMBER, on_change=typed("price")),
                total], spacing=2)], spacing=0),
            padding=8, border_radius=10, bgcolor=ft.Colors.SURFACE_CONTAINER_LOW)

    def render_cart(self):
        self.cart_list.controls = [self.line_card(x) for x in self.state["lines"]] or [
            ft.Container(ft.Text("Chạm vào sản phẩm để thêm vào giỏ.", italic=True), padding=16)]
        self.render_footer()

    def render_footer(self):
        lines = self.state["lines"]
        count = sum(self.qty_of(x) for x in lines)
        try:
            total_text = vnd(self.money()["total"])
        except AppError:
            total_text = "Kiểm tra số lượng / giá"
        editing = [ft.Text("Đang SỬA đơn cũ", color=ft.Colors.ORANGE, weight=ft.FontWeight.BOLD)] \
            if self.state["order_id"] else []
        self.footer.controls = [
            *editing,
            ft.Row([ft.Text(f"{len(lines)} mặt hàng · SL {count}", expand=True),
                    ft.Text(total_text, size=22, weight=ft.FontWeight.BOLD)]),
            ft.FilledButton("THANH TOÁN", icon=ft.Icons.CHECK_CIRCLE, height=50, disabled=not lines,
                            on_click=self.ui.guard(self.open_checkout))]
        self.bottom_bar.content = ft.FilledButton(
            f"Giỏ hàng ({count}) · {total_text}", icon=ft.Icons.SHOPPING_CART, height=50, width=float("inf"),
            disabled=not lines, on_click=self.ui.guard(lambda: self.toggle_cart(True)))

    # ----- Thanh toán -----
    def open_checkout(self):
        self.money()  # báo lỗi số lượng/giá trước khi mở
        self.received = ""
        self.reference = f"TT {datetime.now():%d%H%M%S}"
        self.pay_body = ft.Column(spacing=10, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.render_checkout()
        self.checkout_box = self.ui.dialog(
            "Thanh toán", [self.pay_body],
            [ft.FilledButton("Hoàn tất đơn", icon=ft.Icons.CHECK, on_click=self.ui.guard(self.checkout))],
            width=460)

    def set_payment(self, value):
        self.state["payment"] = value
        self.save_draft()
        self.render_checkout()
        self.ui.page.update()

    def render_checkout(self):
        st = self.state
        total_text = ft.Text("", size=28, weight=ft.FontWeight.BOLD, color=ft.Colors.PRIMARY,
                             text_align=ft.TextAlign.CENTER)
        change_text = ft.Text("", size=16, weight=ft.FontWeight.BOLD)

        def recompute():
            try:
                money = self.money()
            except AppError as err:
                total_text.value = str(err)
                return
            total_text.value = vnd(money["total"])
            change_text.value = ""
            if self.received:
                try:
                    diff = integer(self.received, "Tiền khách đưa") - money["total"]
                    change_text.value = f"Tiền thừa: {vnd(diff)}" if diff >= 0 else f"Còn thiếu: {vnd(-diff)}"
                except AppError as err:
                    change_text.value = str(err)

        def bound(key):
            def handler(e):
                st[key] = e.control.value
                self.save_draft()
                recompute()
                self.ui.page.update()
            return handler

        def discount_done(e=None):  # mã QR phải theo tổng mới
            if st["payment"] == "bank":
                self.render_checkout()
                self.ui.page.update()

        customers = self.s.customers.search(limit=1000)
        options = [(c["id"], f"{c['name']} {c['phone']}") for c in customers]
        chosen = st["customer_id"] if st["customer_id"] != "0" else None  # trống = khách lẻ, gõ được ngay

        def pick_customer(e):
            st["customer_id"] = e.control.value or "0"
            self.save_draft()
            self.render_checkout()
            self.ui.page.update()

        controls = [total_text,
                    segmented(PAYMENT.items(), st["payment"], self.ui.guard_value(self.set_payment)),
                    ft.Row([dropdown("Khách hàng (trống = khách lẻ)", options, chosen, pick_customer,
                                     expand=True, enable_filter=True, editable=True, menu_height=300),
                            *([icon_button(ft.Icons.PERSON_OFF, "Đổi thành khách lẻ",
                                           self.ui.guard(self.no_customer))] if chosen else []),
                            icon_button(ft.Icons.PERSON_ADD, "Khách mới", self.ui.guard(self.new_customer))])]
        cid = int(st["customer_id"] or 0)
        if cid:
            controls.append(ft.Text(f"Công nợ hiện tại: {vnd(self.s.customers.debt(cid))}",
                                    color=ft.Colors.ERROR, weight=ft.FontWeight.BOLD))
        controls.append(ft.TextField(label="Chiết khấu (đ)", value=st["discount"], dense=True,
                                     on_change=bound("discount"), on_blur=discount_done, on_submit=discount_done))
        if st["payment"] == "cash":
            def give(value):
                self.received = str(value)
                self.render_checkout()

            def typed(e):
                self.received = e.control.value
                recompute()
                self.ui.page.update()
            try:
                total = self.money()["total"]
            except AppError:
                total = 0
            quick = [x for x in (50_000, 100_000, 200_000, 500_000) if x > total]
            controls += [
                ft.TextField(label="Khách đưa (đ) - có thể bỏ trống", value=self.received, dense=True,
                             keyboard_type=ft.KeyboardType.NUMBER, on_change=typed),
                ft.Row([ft.OutlinedButton("Đủ tiền", on_click=self.ui.guard(lambda: give(total))),
                        *[ft.OutlinedButton(vnd(x), on_click=self.ui.guard(lambda x=x: give(x))) for x in quick]],
                       wrap=True),
                change_text]
        elif st["payment"] == "debt":
            controls.append(ft.TextField(label="Khách trả trước (đ)", value=st["paid"], dense=True,
                                         on_change=bound("paid")))
        else:
            controls += self.qr_controls()
        controls.append(ft.TextField(label="Ghi chú", value=st["note"], dense=True, on_change=bound("note")))
        recompute()
        self.pay_body.controls = controls

    def qr_controls(self) -> list:
        try:
            found = vietqr.for_shop(self.s.settings, self.money()["total"], self.reference)
        except AppError as err:
            return [ft.Text(str(err))]
        if not found:
            return [ft.Text("Chưa có tài khoản ngân hàng. Quản trị viên nhập ở mục Dữ liệu & Cài đặt.",
                            color=ft.Colors.ERROR)]
        data, caption = found
        return [ft.Row([ft.Image(src=vietqr.png(data), width=220, height=220)],
                       alignment=ft.MainAxisAlignment.CENTER),
                *[ft.Text(x, text_align=ft.TextAlign.CENTER, selectable=True) for x in caption],
                ft.Text("Kiểm tra tiền đã vào tài khoản rồi mới bấm Hoàn tất đơn.", size=12, italic=True,
                        text_align=ft.TextAlign.CENTER)]

    def no_customer(self):
        self.state["customer_id"] = "0"
        self.save_draft()
        self.render_checkout()

    def new_customer(self):
        def submit(d):
            self.state["customer_id"] = str(self.s.customers.save(self.user, d))
            self.save_draft()
            self.render_checkout()
            self.ui.toast("Đã thêm khách hàng.")
        self.ui.form("Khách hàng mới", [Field("name", "Tên *"), Field("phone", "SĐT"),
                     Field("address", "Địa chỉ")], submit, draft="customer_new")

    def checkout(self):
        st = self.state
        total = self.money()["total"]
        if st["payment"] == "cash" and self.received and integer(self.received, "Tiền khách đưa") < total:
            raise AppError("Tiền khách đưa chưa đủ.")
        note = st["note"]
        if st["payment"] == "bank" and not st["order_id"] and self.s.settings.get("bank_account"):
            note = f"{note} [CK: {self.reference}]".strip()  # để đối chiếu sao kê
        order_id = self.s.sales.save_order(
            self.user, self.cart(), sale_type=st["sale_type"], payment=st["payment"],
            customer_id=int(st["customer_id"] or 0) or None, discount=st["discount"] or 0,
            paid=st["paid"] or 0, note=note, order_id=st["order_id"])
        self.ui.close(self.checkout_box)
        self.clear()
        show_order(self.ui, order_id)

    def clear(self):
        self.ui.drop_draft(self.DRAFT)
        self.state = self.empty()
        if self.ui.narrow:
            self.toggle_cart(False)
        else:
            self.ui.go(self.name)

    def ask_clear(self):
        if self.state["lines"] or self.state["order_id"]:
            self.ui.confirm("Bỏ toàn bộ giỏ hàng hiện tại?", self.clear)
