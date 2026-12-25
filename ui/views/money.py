"""Khách & công nợ, khấu hao, thu chi, báo cáo."""
from datetime import date

import flet as ft

from services import reports
from services.finance import CASH_LABEL, DEP_KIND, VOUCHER
from services.printing import Document, PdfRenderer
from services.validators import vnd

from ..widgets import BaseView, Field, dropdown, icon_button, table
from .overview import bar_chart

METHODS = [("cash", "Tiền mặt"), ("bank", "Chuyển khoản")]


class CustomerView(BaseView):
    name = "Khách & Công nợ"
    icon = ft.Icons.PEOPLE

    def toolbar(self):
        self.query = self.search_box("Tìm tên hoặc SĐT")
        self.only_debt = ft.Switch(label="Chỉ khách đang nợ", on_change=self.ui.guard(self.refresh))
        return [self.query, self.only_debt,
                self.button("Thêm khách", lambda: self.edit(None), ft.Icons.PERSON_ADD, True)]

    def content(self):
        rows = []
        for c in self.s.customers.search(self.query.value or "", bool(self.only_debt.value)):
            rows.append([c["name"], c["phone"], c["address"], vnd(c["debt"]), ft.Row([
                icon_button(ft.Icons.EDIT, "Sửa liên hệ", self.ui.guard(lambda c=c: self.edit(c))),
                icon_button(ft.Icons.PAYMENTS, "Thu nợ", self.ui.guard(lambda c=c: self.pay(c))),
                icon_button(ft.Icons.HISTORY, "Sổ nợ", self.ui.guard(lambda c=c: self.history(c)))], spacing=0)])
        return [ft.Text(f"Tổng công nợ: {vnd(self.s.customers.total_debt())}", weight=ft.FontWeight.BOLD),
                table(["Tên", "SĐT", "Địa chỉ", "Công nợ", "Thao tác"], rows, (3,))]

    def edit(self, c):
        v = c or {}
        fields = [Field("name", "Tên *", v.get("name", "")), Field("phone", "SĐT", v.get("phone", "")),
                  Field("address", "Địa chỉ", v.get("address", "")), Field("email", "Email", v.get("email", ""))]
        if not c:
            fields.append(Field("opening_debt", "Công nợ đầu kỳ (sổ cũ)", "0"))

        def submit(d):
            self.s.customers.save(self.user, d, c["id"] if c else None)
            self.done("Đã lưu khách hàng.")
        self.ui.form("Khách hàng", fields, submit, draft=f"customer_{c['id'] if c else 'new'}")

    def pay(self, c):
        def submit(d):
            self.s.customers.pay_debt(self.user, c["id"], d["amount"], d["method"], d["note"])
            self.done("Đã thu nợ.")
        self.ui.form(f"Thu nợ {c['name']} (đang nợ {vnd(c['debt'])})", [
            Field("amount", "Số tiền thu *"), Field("method", "Bằng", "cash", METHODS), Field("note", "Ghi chú")],
            submit, draft=f"debt_{c['id']}")

    def history(self, c):
        self.ui.dialog(f"Sổ nợ {c['name']}", [table(
            ["Lúc", "Loại", "Số tiền", "Ghi chú"],
            [[r["at"], r["ref_type"], vnd(r["amount"]), r["note"]] for r in self.s.customers.history(c["id"])])],
            width=760)


class DepreciationView(BaseView):
    name = "Khấu hao"
    icon = ft.Icons.TRENDING_DOWN

    def toolbar(self):
        self.kind = dropdown("Loại", [("all", "Tất cả"), *DEP_KIND.items()], "all",
                             self.ui.guard(self.refresh), width=220)
        return [self.kind, self.button("Hàng hỏng / hết hạn", self.write_off, ft.Icons.DELETE_SWEEP, True),
                self.button("Thêm thiết bị", self.add_asset, ft.Icons.CHAIR),
                self.button("Trích khấu hao tháng", self.post_month, ft.Icons.EVENT_REPEAT)]

    def content(self):
        kind = None if self.kind.value in (None, "all") else self.kind.value
        entries = self.s.depreciation.entries(kind)
        assets = self.s.depreciation.repo.assets.all()
        return [
            table(["Lúc", "Loại", "Mục", "SL", "Giá trị", "Người nhập", "Ghi chú", ""],
                  [[r["at"], DEP_KIND[r["kind"]], r["item"], r["qty"], vnd(r["amount"]), r["user"], r["note"],
                    "" if r["return_item_id"] else icon_button(
                        ft.Icons.UNDO, "Hủy dòng", self.ui.guard(lambda i=r["id"]: self.cancel(i)))]
                   for r in entries], (3, 4)),
            ft.Text("Tài sản / thiết bị cửa hàng", weight=ft.FontWeight.BOLD),
            table(["Tên", "Nguyên giá", "Thu hồi", "Số tháng", "Từ ngày", ""],
                  [[a["name"], vnd(a["cost"]), vnd(a["salvage"]), a["months"], a["start_date"], icon_button(
                      ft.Icons.DELETE, "Xóa tài sản", self.ui.guard(lambda i=a["id"]: self.remove_asset(i)))]
                   for a in assets])]

    def cancel(self, entry_id):
        def go():
            self.s.depreciation.cancel_entry(self.user, entry_id)
            self.done("Đã hủy dòng khấu hao.")
        self.ui.confirm("Hủy dòng khấu hao này? Hàng hóa sẽ được cộng lại vào kho.", go)

    def remove_asset(self, asset_id):
        def go():
            self.s.depreciation.delete_asset(self.user, asset_id)
            self.done("Đã xóa tài sản.")
        self.ui.confirm("Xóa tài sản này?", go)

    def write_off(self):
        products, _ = self.s.catalog.search(limit=1000)

        def submit(d):
            self.s.depreciation.write_off(self.user, int(d["product"] or 0), d["qty"], d["kind"], d["note"])
            self.done("Đã ghi khấu hao và trừ kho.")
        self.ui.form("Khấu hao hàng hóa", [
            Field("product", "Sản phẩm *", "", [(p["id"], f"{p['name']} (còn {p['stock']})") for p in products]),
            Field("qty", "Số lượng *"),
            Field("kind", "Loại", "damaged", [("damaged", "Hư hỏng"), ("expired", "Hết hạn")]),
            Field("note", "Ghi chú *")], submit, draft="writeoff")

    def add_asset(self):
        def submit(d):
            self.s.depreciation.add_asset(self.user, d["name"], d["cost"], d["salvage"], d["months"], d["start"])
            self.done("Đã thêm tài sản.")
        self.ui.form("Thiết bị cửa hàng", [
            Field("name", "Tên *"), Field("cost", "Nguyên giá *"), Field("salvage", "Giá trị thu hồi", "0"),
            Field("months", "Số tháng khấu hao *", "36"),
            Field("start", "Ngày sử dụng (YYYY-MM-DD)", date.today().isoformat())], submit, draft="asset")

    def post_month(self):
        def submit(d):
            count = self.s.depreciation.post_month(self.user, d["period"].strip())
            self.done(f"Đã trích {count} tài sản.")
        self.ui.form("Trích khấu hao đường thẳng",
                     [Field("period", "Kỳ (YYYY-MM)", date.today().strftime("%Y-%m"))], submit)


class CashView(BaseView):
    name = "Thu chi"
    icon = ft.Icons.ACCOUNT_BALANCE_WALLET

    def toolbar(self):
        self.query = self.search_box("Tìm nội dung hoặc ngày")
        return [self.query, self.button("Lập phiếu", self.voucher, ft.Icons.ADD, True),
                self.button("Chốt ca", self.close_shift, ft.Icons.LOCK_CLOCK)]

    def content(self):
        money, shift = self.s.finance.balances(), self.s.finance.shift_summary()
        rows = []
        for r in self.s.finance.cash_entries(self.query.value or ""):
            action = ""
            if r["ref_type"] == "voucher":
                action = icon_button(ft.Icons.UNDO, "Hủy phiếu", self.ui.guard(lambda r=r: self.reverse(r["id"])))
            rows.append([r["id"], r["at"], CASH_LABEL.get(r["category"], r["category"]),
                         "Tiền mặt" if r["method"] == "cash" else "CK", vnd(r["amount"]), r["user"],
                         r["note"], action])
        return [ft.Text(f"Quỹ tiền mặt: {vnd(money['cash'])} · Ngân hàng: {vnd(money['bank'])}",
                        weight=ft.FontWeight.BOLD),
                ft.Text(f"Ca hiện tại: đầu ca {vnd(shift['opening'])}, phát sinh {vnd(shift['moved'])}, "
                        f"phải có {vnd(shift['expected'])}"),
                table(["#", "Lúc", "Loại", "PT", "Số tiền", "Người", "Nội dung", ""], rows, (4,))]

    def voucher(self):
        def submit(d):
            self.s.finance.add_voucher(self.user, d["kind"], d["amount"], d["method"], d["note"])
            self.done("Đã ghi phiếu.")
        self.ui.form("Phiếu thu / chi", [
            Field("kind", "Loại", "expense", list(VOUCHER.items())), Field("amount", "Số tiền *"),
            Field("method", "Bằng", "cash", METHODS), Field("note", "Nội dung *")], submit, draft="voucher")

    def reverse(self, voucher_id):
        def go():
            self.s.finance.reverse_voucher(self.user, voucher_id)
            self.done("Đã ghi bút toán đảo.")
        self.ui.confirm(f"Hủy phiếu #{voucher_id}?", go)

    def close_shift(self):
        def submit(d):
            def go():
                diff = self.s.finance.close_shift(self.user, d["counted"], d["note"])
                self.ui.drop_draft("shift")
                self.done(f"Đã chốt ca. Chênh lệch: {vnd(diff)}.")
            # Mở hộp xác nhận sau khi form đóng.
            async def ask():
                self.ui.confirm(f"Chốt ca với số tiền đếm được {d['counted']}?", go)
                self.ui.page.update()
            self.ui.page.run_task(ask)
        self.ui.form("Chốt ca", [Field("counted", "Tiền mặt đếm được *"), Field("note", "Ghi chú")],
                     submit, draft="shift")


class ReportView(BaseView):
    name = "Báo cáo"
    icon = ft.Icons.BAR_CHART
    GROUPS = [("day", "Theo ngày"), ("month", "Theo tháng"), ("category", "Theo nhóm hàng"),
              ("staff", "Theo nhân viên"), ("customer_debt", "Công nợ theo khách")]

    def toolbar(self):
        today = date.today()
        self.start = ft.TextField(label="Từ ngày", value=today.replace(day=1).isoformat(), width=150, dense=True)
        self.end = ft.TextField(label="Đến ngày", value=today.isoformat(), width=150, dense=True)
        self.by = dropdown("Nhóm", self.GROUPS, "day", self.ui.guard(self.refresh), width=220)
        return [self.start, self.end, self.by, self.button("Xem", self.refresh, ft.Icons.SEARCH, True),
                self.button("CSV", lambda: self.export("csv")), self.button("Excel", lambda: self.export("xlsx")),
                self.button("PDF", lambda: self.export("pdf"))]

    def content(self):
        rows = self.s.reports.table(self.by.value, self.start.value, self.end.value)
        summary = [r for r in rows[1:9]]
        data = self.s.reports.grouped(self.by.value, self.start.value, self.end.value)
        return [table(["Chỉ tiêu", "Giá trị"], [[a, vnd(b)] for a, b in summary], (1,)),
                ft.Text("Biểu đồ", weight=ft.FontWeight.BOLD), bar_chart(data[:31])]

    async def export(self, kind):
        rows = self.s.reports.table(self.by.value, self.start.value, self.end.value)
        if kind == "csv":
            payload = reports.to_csv(rows)
        elif kind == "xlsx":
            payload = reports.to_xlsx(rows)
        else:
            money = lambda x: vnd(x) if isinstance(x, int) else str(x)
            lines = [(str(r[0]), "", money(r[2]) if len(r) > 2 else "", money(r[1])) for r in rows[1:] if r]
            payload = PdfRenderer().render(Document(
                "BÁO CÁO KINH DOANH", [self.s.settings.get("shop_name")], [f"{rows[0][1]}"], lines, footer="",
                columns=("Chỉ tiêu / Nhóm", "", "Lãi gộp", "Giá trị")))
        await self.ui.save_file(f"bao_cao_{self.start.value}_{self.end.value}.{kind}", payload)
