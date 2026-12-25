"""Sản phẩm & kho."""
import flet as ft

from config import PAGE_SIZE
from services.validators import vnd

from ..widgets import BaseView, CategoryFilter, Field, dropdown, icon_button, row_menu, table

STATES = [("all", "Tất cả tồn kho"), ("ok", "Còn đủ"), ("low", "Sắp hết"), ("out", "Hết hàng")]


class ProductView(BaseView):
    name = "Sản phẩm & Kho"
    icon = ft.Icons.INVENTORY_2

    def __init__(self, ui):
        super().__init__(ui)
        self.page_no = 0

    def cat_options(self, first="(Không phân nhóm)"):
        return [("0", first)] + [(c["id"], c["path"]) for c in self.s.catalog.categories()]

    def toolbar(self):
        self.query = self.search_box("Tìm theo mã hoặc tên")
        self.query.on_change = self.ui.guard(self.first_page)
        self.filter = CategoryFilter(self.ui, self.first_page, width=240)
        self.state = dropdown("Trạng thái", STATES, "all", self.ui.guard(self.first_page), width=180)
        return [self.query, self.filter.supplier, self.filter.group, self.state,
                self.button("Thêm sản phẩm", lambda: self.edit(None), ft.Icons.ADD, True),
                self.button("Thêm NCC / nhóm", self.add_category, ft.Icons.CREATE_NEW_FOLDER),
                self.button("Sửa / xóa nhóm", self.manage_categories, ft.Icons.FOLDER_COPY)]

    def first_page(self):
        self.page_no = 0
        self.refresh()

    def turn(self, step):
        self.page_no += step
        self.refresh()

    def content(self):
        rows, total = self.s.catalog.search(
            self.query.value or "", self.filter.value, self.state.value or "all",
            PAGE_SIZE, self.page_no * PAGE_SIZE)
        data = []
        paths = {c["id"]: c["path"].partition(" > ") for c in self.s.catalog.categories()}
        for p in rows:
            supplier, _, group = paths.get(p["category_id"], ("", "", ""))
            warn = "Hết" if p["stock"] == 0 else ("Thấp" if p["stock"] <= p["min_stock"] else "")
            actions = ft.Row([
                icon_button(ft.Icons.ADD_BOX, "Nhập hàng", self.ui.guard(lambda p=p: self.receive(p))),
                row_menu([("Sửa sản phẩm", ft.Icons.EDIT, self.ui.guard(lambda p=p: self.edit(p))),
                          ("Kiểm kê", ft.Icons.FACT_CHECK, self.ui.guard(lambda p=p: self.stocktake(p))),
                          ("Thẻ kho", ft.Icons.HISTORY, self.ui.guard(lambda p=p: self.history(p))),
                          ("Xóa", ft.Icons.DELETE, self.ui.guard(lambda p=p: self.remove(p)))])], spacing=0)
            data.append([p["code"], p["name"], supplier, group, f"{p['stock']} {p['unit']}", warn,
                         vnd(p["cost_price"]), vnd(p["retail_price"]), vnd(p["wholesale_price"]), actions])
        pages = max((total - 1) // PAGE_SIZE + 1, 1)
        nav = ft.Row([
            ft.IconButton(ft.Icons.CHEVRON_LEFT, disabled=self.page_no == 0,
                          on_click=self.ui.guard(lambda: self.turn(-1))),
            ft.Text(f"Trang {self.page_no + 1}/{pages} · {total} sản phẩm"),
            ft.IconButton(ft.Icons.CHEVRON_RIGHT, disabled=self.page_no + 1 >= pages,
                          on_click=self.ui.guard(lambda: self.turn(1)))])
        return [table(["Mã", "Tên", "Nhà cung cấp", "Nhóm", "Tồn", "Cảnh báo", "Giá vốn", "Giá lẻ", "Giá sỉ", "Thao tác"],
                      data, (4, 6, 7, 8)), nav]

    def edit(self, p):
        v = p or {}
        fields = [Field("code", "Mã (bỏ trống để tự sinh)", v.get("code", "")),
                  Field("name", "Tên sản phẩm *", v.get("name", "")),
                  Field("category_id", "Nhà cung cấp > Nhóm hàng", str(v.get("category_id") or 0), self.cat_options()),
                  Field("unit", "Đơn vị tính", v.get("unit", "cái")),
                  Field("cost_price", "Giá vốn", str(v.get("cost_price", 0))),
                  Field("retail_price", "Giá bán lẻ *", str(v.get("retail_price", ""))),
                  Field("wholesale_price", "Giá bán sỉ (trống = giá lẻ)", str(v.get("wholesale_price", ""))),
                  Field("min_stock", "Ngưỡng cảnh báo tồn", str(v.get("min_stock", 5)))]
        if not p:
            fields.append(Field("stock", "Tồn đầu kỳ", "0"))

        def submit(data):
            data["category_id"] = int(data["category_id"] or 0) or None
            self.s.catalog.save_product(self.user, data, p["id"] if p else None)
            self.done("Đã lưu sản phẩm.")

        self.ui.form("Sửa sản phẩm" if p else "Thêm sản phẩm", fields, submit,
                     draft=f"product_{p['id'] if p else 'new'}")

    def add_category(self):
        def submit(data):
            self.s.catalog.add_category(self.user, data["name"], int(data["parent"] or 0) or None)
            self.reload_categories()
            self.done("Đã thêm.")

        self.ui.form("Thêm nhà cung cấp / nhóm hàng", [Field("name", "Tên *"),
                     Field("parent", "Thuộc", "0", self.cat_options("(Là nhà cung cấp mới)"))], submit)

    def reload_categories(self):
        self.filter.reload()

    def manage_categories(self):
        def rename(cid):
            def submit(d):
                self.s.catalog.rename_category(self.user, cid, d["name"])
                self.ui.close(box)
                self.reload_categories()
                self.done("Đã đổi tên nhóm.")
            current = self.s.catalog.repo.categories.get(cid)["name"]
            self.ui.form("Đổi tên nhóm", [Field("name", "Tên mới", current)], submit)

        def remove(cid):
            def go():
                self.s.catalog.delete_category(self.user, cid)
                self.ui.close(box)
                self.reload_categories()
                self.done("Đã xóa nhóm.")
            self.ui.confirm("Xóa nhóm này?", go)

        box = self.ui.dialog("Nhóm hàng", [table(["Nhóm", ""], [[c["path"], ft.Row([
            icon_button(ft.Icons.EDIT, "Đổi tên", self.ui.guard(lambda i=c["id"]: rename(i))),
            icon_button(ft.Icons.DELETE, "Xóa", self.ui.guard(lambda i=c["id"]: remove(i)))], spacing=0)]
            for c in self.s.catalog.categories()])])

    def receive(self, p):
        def submit(d):
            self.s.catalog.receive(self.user, p["id"], d["qty"], d["cost"], d["method"], d["note"])
            self.done("Đã nhập hàng.")

        self.ui.form(f"Nhập hàng: {p['name']}", [
            Field("qty", "Số lượng *"), Field("cost", "Giá nhập/đơn vị *", str(p["cost_price"])),
            Field("method", "Chi tiền bằng", "cash",
                  [("cash", "Tiền mặt"), ("bank", "Chuyển khoản"), ("none", "Không ghi phiếu chi")]),
            Field("note", "Ghi chú")], submit, draft=f"receive_{p['id']}")

    def stocktake(self, p):
        def submit(d):
            diff = self.s.catalog.stocktake(self.user, p["id"], d["counted"], d["note"])
            self.done(f"Đã kiểm kê. Chênh lệch: {diff:+d}.")

        self.ui.form(f"Kiểm kê: {p['name']} (sổ: {p['stock']})",
                     [Field("counted", "Số đếm thực tế *"), Field("note", "Ghi chú")], submit,
                     draft=f"stocktake_{p['id']}")

    def history(self, p):
        rows = self.s.catalog.stock_history(p["id"])
        self.ui.dialog(f"Thẻ kho: {p['name']}", [table(
            ["Lúc", "Loại", "Thay đổi", "Tồn sau", "Người", "Ghi chú"],
            [[r["at"], r["ref_type"], f"{r['amount']:+d}", r["balance_after"], r["user"], r["note"]]
             for r in rows])], width=900)

    def remove(self, p):
        def go():
            self.s.catalog.delete_product(self.user, p["id"])
            self.done("Đã xóa sản phẩm.")
        self.ui.confirm(f"Xóa sản phẩm '{p['name']}'?", go)
