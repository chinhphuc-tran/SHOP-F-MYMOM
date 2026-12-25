"""Chứng từ ảnh, dữ liệu & cài đặt, tài khoản, nhật ký."""
import flet as ft

from services import AppError, vietqr
from services.vietqr import BANKS

from ..widgets import BaseView, Field, dropdown, icon_button, table


class DocumentsView(BaseView):
    name = "Chứng từ"
    icon = ft.Icons.PHOTO_LIBRARY

    def toolbar(self):
        self.query = self.search_box("Tìm tên file hoặc ghi chú")
        self.note = ft.TextField(label="Ghi chú cho file sắp tải", width=260, dense=True)
        return [self.query, self.note,
                self.button("Tải ảnh chứng từ / sổ giấy", self.upload, ft.Icons.UPLOAD, True)]

    async def upload(self):
        picked = await self.ui.pick_file(["jpg", "jpeg", "png", "webp", "pdf"])
        if picked:
            self.s.attachments.add(self.user, picked[0], picked[1], self.note.value)
            self.done("Đã lưu vào cơ sở dữ liệu.")

    def content(self):
        rows = []
        for a in self.s.attachments.list(self.query.value or ""):
            rows.append([a["filename"], a["note"], a["created_at"], f"{a['size'] // 1024} KB", ft.Row([
                icon_button(ft.Icons.VISIBILITY, "Xem", self.ui.guard(lambda a=a: self.view(a["id"]))),
                icon_button(ft.Icons.DOWNLOAD, "Tải về", self.ui.guard(lambda a=a: self.download(a["id"]))),
                icon_button(ft.Icons.DELETE, "Xóa", self.ui.guard(lambda a=a: self.remove(a["id"])))], spacing=0)])
        return [table(["File", "Ghi chú", "Ngày", "Dung lượng", "Thao tác"], rows)]

    def view(self, aid):
        a = self.s.attachments.get(aid)
        if a["mime"].startswith("image/"):
            self.ui.dialog(a["filename"], [ft.Image(src=bytes(a["data"]), fit=ft.BoxFit.CONTAIN, height=420)])
        else:
            self.ui.toast("File PDF: bấm Tải về để mở.")

    async def download(self, aid):
        a = self.s.attachments.get(aid)
        await self.ui.save_file(a["filename"], bytes(a["data"]))

    def remove(self, aid):
        def go():
            self.s.attachments.delete(self.user, aid)
            self.done("Đã xóa chứng từ.")
        self.ui.confirm("Xóa chứng từ này?", go)


class DataView(BaseView):
    name = "Dữ liệu & Cài đặt"
    icon = ft.Icons.SETTINGS

    def content(self):
        get = self.s.settings.get
        is_admin = self.user.can("restore_data")
        settings = [("shop_name", "Tên cửa hàng"), ("shop_address", "Địa chỉ"), ("shop_phone", "SĐT"),
                    ("tax_rate", "Thuế suất % trên đơn (0 = không tính)"),
                    ("printer_host", "IP máy in nhiệt"), ("printer_port", "Cổng máy in")]
        inputs = {k: ft.TextField(label=label, value=get(k), width=320) for k, label in settings}
        allow = ft.Switch(label="Cho phép tự đăng ký tài khoản nhân viên", value=get("allow_register") == "1",
                          disabled=not self.user.can("manage_registration"))

        def save():
            values = {k: f.value for k, f in inputs.items()}
            values["allow_register"] = "1" if allow.value else "0"
            self.s.settings.save(self.user, values)
            self.done("Đã lưu cài đặt.")

        bank_admin = self.user.can("manage_bank")
        banks = [("", "(Chưa dùng)"), *sorted(BANKS.items(), key=lambda x: x[1].lower())]
        if bank_admin:
            bank = dropdown("Ngân hàng", banks, get("bank_bin"), width=320, menu_height=320)
            account = ft.TextField(label="Số tài khoản", value=get("bank_account"), width=320)
            holder = ft.TextField(label="Tên chủ tài khoản", value=get("bank_holder"), width=320)

            def save_bank():
                self.s.settings.save(self.user, {"bank_bin": bank.value or "", "bank_account": account.value,
                                                 "bank_holder": holder.value})
                self.done("Đã lưu tài khoản ngân hàng.")

            def test_qr():
                found = vietqr.for_shop(self.s.settings, 10000, "THU QR")
                if not found:
                    raise AppError("Hãy lưu tài khoản trước.")
                self.ui.dialog("Quét thử bằng app ngân hàng (đừng bấm chuyển)", [
                    ft.Row([ft.Image(src=vietqr.png(found[0]), width=260, height=260)],
                           alignment=ft.MainAxisAlignment.CENTER),
                    *[ft.Text(x, text_align=ft.TextAlign.CENTER) for x in found[1]]], width=420)

            bank_box = [ft.Row([bank, account, holder], wrap=True),
                        ft.Row([self.button("Lưu tài khoản", save_bank, ft.Icons.SAVE, True),
                                self.button("Xem QR thử", test_qr, ft.Icons.QR_CODE)], wrap=True)]
        else:
            current = f"{BANKS.get(get('bank_bin'), '')} {get('bank_account')} {get('bank_holder')}".strip()
            bank_box = [ft.Text(current or "Chưa cấu hình."), ft.Text("Chỉ Quản trị viên được sửa.", size=12)]

        backups = []
        for name in self.s.backup.list()[:15]:
            action = ""
            if is_admin:
                action = icon_button(ft.Icons.RESTORE, "Khôi phục", self.ui.guard(lambda n=name: self.restore(n)))
            backups.append([name, action])
        return [
            ft.Text("Tài khoản nhận chuyển khoản (mã QR trên hóa đơn)", weight=ft.FontWeight.BOLD),
            *bank_box, ft.Divider(),
            ft.Text("Thông tin cửa hàng, thuế, máy in", weight=ft.FontWeight.BOLD),
            ft.Row(list(inputs.values()), wrap=True), allow, self.button("Lưu cài đặt", save, ft.Icons.SAVE, True),
            ft.Divider(), ft.Text("Chuyển sổ giấy: import CSV/Excel", weight=ft.FontWeight.BOLD),
            ft.Row([self.button("Mẫu sản phẩm", lambda: self.template("products"), ft.Icons.DOWNLOAD),
                    self.button("Import sản phẩm + tồn đầu kỳ", lambda: self.load("products"), ft.Icons.UPLOAD),
                    self.button("Mẫu khách hàng", lambda: self.template("customers"), ft.Icons.DOWNLOAD),
                    self.button("Import khách + nợ đầu kỳ", lambda: self.load("customers"), ft.Icons.UPLOAD)],
                   wrap=True),
            ft.Text("Số dư quỹ đầu kỳ: vào Thu chi - Lập phiếu - 'Góp vốn / số dư đầu kỳ'.", size=12),
            ft.Divider(), ft.Text("Sao lưu & khôi phục (thư mục backups/)", weight=ft.FontWeight.BOLD),
            ft.Row([self.button("Sao lưu ngay", self.backup, ft.Icons.BACKUP, True),
                    *([self.button("Tạo lại dữ liệu mẫu", self.sample, ft.Icons.RESTART_ALT)] if is_admin else [])],
                   wrap=True),
            table(["File sao lưu", ""], backups)]

    async def template(self, kind):
        await self.ui.save_file(f"mau_{kind}.csv", self.s.imports.template(kind))

    async def load(self, kind):
        picked = await self.ui.pick_file(["csv", "xlsx"])
        if picked:
            count = self.s.imports.import_file(self.user, kind, *picked)
            self.done(f"Đã import {count} dòng.")

    def backup(self):
        self.done(f"Đã sao lưu: {self.s.backup.backup(self.user)}")

    def restore(self, name):
        def go():
            self.s.backup.restore(self.user, name)
            self.ui.sign_out("Đã khôi phục dữ liệu. Vui lòng đăng nhập lại.")
        self.ui.confirm(f"Khôi phục từ {name}? Dữ liệu hiện tại sẽ được sao lưu trước rồi bị thay thế.", go)

    def sample(self):
        def go():
            self.s.backup.reset_sample(self.user)
            self.ui.reset_views()
            self.done("Đã tạo lại dữ liệu mẫu.")
        self.ui.confirm("XÓA toàn bộ dữ liệu bán hàng hiện tại và thay bằng dữ liệu mẫu? "
                        "(Có sao lưu tự động trước khi xóa.)", go)


class AccountView(BaseView):
    name = "Tài khoản"
    icon = ft.Icons.MANAGE_ACCOUNTS

    def content(self):
        users = self.s.auth.list_users(self.user)
        rows = []
        for u in users:
            action = ""
            if self.user.can("delete_user") and u["role"] == "staff":
                action = icon_button(ft.Icons.DELETE, "Xóa tài khoản", self.ui.guard(lambda u=u: self.remove(u)))
            rows.append([u["username"], u["full_name"],
                         "Quản trị viên" if u["role"] == "admin" else "Nhân viên", u["created_at"], action])
        return [ft.Text(f"Bạn: {self.user.full_name} ({self.user.role_label})"),
                ft.Row([self.button("Đổi mật khẩu", self.change_password, ft.Icons.PASSWORD, True),
                        self.button("Đăng xuất", self.ui.ask_sign_out, ft.Icons.LOGOUT)], wrap=True),
                table(["Tên đăng nhập", "Họ tên", "Vai trò", "Ngày tạo", ""], rows)]

    def change_password(self):
        def submit(d):
            self.s.auth.change_password(self.user, d["old"], d["new"], d["confirm"])
            self.ui.toast("Đã đổi mật khẩu.")
        self.ui.form("Đổi mật khẩu", [Field("old", "Mật khẩu hiện tại", password=True),
                     Field("new", "Mật khẩu mới", password=True),
                     Field("confirm", "Nhập lại", password=True)], submit)  # không lưu nháp mật khẩu

    def remove(self, u):
        def go():
            self.s.auth.delete_user(self.user, u["id"])
            self.done("Đã xóa tài khoản.")
        self.ui.confirm(f"Xóa tài khoản '{u['username']}'?", go)


class AuditView(BaseView):
    name = "Nhật ký"
    icon = ft.Icons.HISTORY
    permission = "view_audit"

    def toolbar(self):
        self.query = self.search_box("Người dùng, thao tác, đối tượng")
        return [self.query]

    def content(self):
        rows = []
        for r in self.s.auth.audit_entries(self.user, self.query.value or ""):
            def detail(r=r):
                self.ui.dialog(f"#{r['id']} {r['action']} {r['entity']}", [
                    ft.Text("Giá trị cũ:", weight=ft.FontWeight.BOLD), ft.Text(r["old_value"] or "-", selectable=True),
                    ft.Text("Giá trị mới:", weight=ft.FontWeight.BOLD), ft.Text(r["new_value"] or "-", selectable=True)])
            rows.append([r["at"], r["username"], r["action"], r["entity"], r["entity_id"] or "",
                         icon_button(ft.Icons.INFO, "Chi tiết", self.ui.guard(detail))])
        return [table(["Lúc", "Ai", "Thao tác", "Đối tượng", "ID", ""], rows)]
