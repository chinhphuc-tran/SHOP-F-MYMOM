"""Khung ứng dụng: đăng nhập, điều hướng co giãn, xác nhận thoát."""
import flet as ft

import config
from repositories import SqliteDatabase
from services import AppError, Services
from ui.views import ALL_VIEWS
from ui.widgets import UI

_services: Services | None = None
NARROW = 800
COMPACT = 1150
PHONE_TABS = ["Bán hàng", "Đơn hàng", "Sản phẩm & Kho"]
MENU = [("Bán hàng", ["Bán hàng", "Đơn hàng", "Đổi / Trả"]),
        ("Hàng hóa & khách", ["Sản phẩm & Kho", "Khách & Công nợ", "Khấu hao"]),
        ("Tiền & báo cáo", ["Tổng quan", "Thu chi", "Báo cáo"]),
        ("Hệ thống", ["Chứng từ", "Dữ liệu & Cài đặt", "Tài khoản", "Nhật ký"])]


def get_services() -> Services:
    """Một kết nối CSDL dùng chung cho mọi phiên (kể cả nhiều trình duyệt)."""
    global _services
    if _services is None:
        config.ensure_dirs()
        _services = Services(SqliteDatabase(config.DB_PATH))
    return _services


class ShopApp(UI):
    def __init__(self, page: ft.Page, services: Services):
        super().__init__(page, services)
        self.views, self.current = {}, None
        self.narrow = self.compact = False
        page.title = "Quản lý cửa hàng"
        page.theme = ft.Theme(color_scheme_seed=ft.Colors.TEAL)
        page.padding = 0
        page.on_resize = self.resized
        if not page.web and not page.platform.is_mobile():
            page.window.prevent_close = True
            page.window.on_event = self.window_event
        self.show_login()

    async def page_launch(self, path: str):
        import webbrowser
        from pathlib import Path
        webbrowser.open(Path(path).resolve().as_uri())

    async def window_event(self, e):
        if e.type == ft.WindowEventType.CLOSE:
            async def leave():
                await self.page.window.destroy()
            self.confirm("Thoát ứng dụng? Dữ liệu đã lưu và bản nháp được giữ lại.", leave)
            self.page.update()

    # ----- Đăng nhập -----
    def show_login(self, message: str = "", register: bool | None = None):
        self.user, self.views, self.current = None, {}, None
        first = not self.s.auth.has_users()
        register = first if register is None else register
        fields = {"username": ft.TextField(label="Tên đăng nhập", autofocus=True)}
        if register:
            fields["full_name"] = ft.TextField(label="Họ tên")
        fields["password"] = ft.TextField(label="Mật khẩu", password=True, can_reveal_password=True)
        if register:
            fields["confirm"] = ft.TextField(label="Nhập lại mật khẩu", password=True, can_reveal_password=True)

        def submit():
            values = {k: f.value or "" for k, f in fields.items()}
            user = (self.s.auth.register(**values) if register
                    else self.s.auth.login(values["username"], values["password"]))
            self.start(user)

        handler = self.guard(submit)
        fields["confirm" if register else "password"].on_submit = handler
        heading = "Tạo tài khoản Quản trị đầu tiên" if first else ("Đăng ký nhân viên" if register else "Đăng nhập")
        controls = [ft.Text(heading, size=22, weight=ft.FontWeight.BOLD), ft.Text(message), *fields.values(),
                    ft.FilledButton("Đăng ký" if register else "Đăng nhập", on_click=handler)]
        if not first and (register or self.s.settings.get("allow_register") == "1"):
            controls.append(ft.TextButton(
                "Đã có tài khoản? Đăng nhập" if register else "Đăng ký tài khoản mới",
                on_click=self.guard(lambda: self.show_login(register=not register))))
        self.page.controls.clear()
        self.page.add(ft.SafeArea(ft.Container(ft.Column(
            [ft.Container(ft.Column(controls, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, spacing=12),
                          width=380, padding=20)],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER, scroll=ft.ScrollMode.AUTO),
            alignment=ft.Alignment.CENTER), expand=True))

    def start(self, user):
        self.user = user
        self.reset_views()
        self.go(next(iter(self.views)))

    def reset_views(self):
        current = self.current
        self.views = {v.name: v(self) for v in ALL_VIEWS
                      if self.user.can(getattr(v, "permission", "business"))}
        if current:
            self.current = current

    def sign_out(self, message: str = ""):
        while self._stack:
            self.close()
        self.show_login(message)

    def ask_sign_out(self):
        def go():
            self.s.auth.logout(self.user)
            self.sign_out("Đã đăng xuất.")
        self.confirm("Đăng xuất khỏi ứng dụng?", go)

    # ----- Điều hướng -----
    def resized(self, e=None):
        width = self.page.width or 1200
        if self.user and (width < NARROW, width < COMPACT) != (self.narrow, self.compact):
            self.go(self.current)

    def go(self, name: str):
        self.current = name
        view = self.views[name]
        width = self.page.width or 1200
        self.narrow, self.compact = width < NARROW, width < COMPACT
        try:
            body = view.build()
        except AppError as err:
            self.sign_out(str(err))
            return
        area = ft.Container(body, padding=12, expand=True)
        if self.narrow:
            layout = ft.Column([area, self.bottom_nav(name)], expand=True, spacing=0)
        else:
            layout = ft.Row([self.side_menu(name), ft.VerticalDivider(width=1), area], expand=True, spacing=0,
                            vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        self.page.controls.clear()
        self.page.add(ft.SafeArea(layout, expand=True))

    def menu_item(self, label, icon, selected, handler, compact=False) -> ft.Control:
        color = ft.Colors.ON_PRIMARY_CONTAINER if selected else None
        content = [ft.Icon(icon, color=color)]
        if not compact:
            content.append(ft.Text(label, color=color, weight=ft.FontWeight.BOLD if selected else None))
        return ft.Container(
            ft.Row(content, spacing=12), padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            border_radius=24, ink=True, tooltip=label if compact else None, on_click=handler,
            bgcolor=ft.Colors.PRIMARY_CONTAINER if selected else None)

    def side_menu(self, current: str) -> ft.Control:
        """Menu chia nhóm; thu gọn chỉ còn biểu tượng khi cửa sổ vừa phải."""
        items = []
        for group, names in MENU:
            names = [n for n in names if n in self.views]
            if not self.compact:
                items.append(ft.Container(ft.Text(group.upper(), size=11, color=ft.Colors.OUTLINE),
                                          padding=ft.Padding.only(left=14, top=10)))
            items += [self.menu_item(n, self.views[n].icon, n == current,
                                     self.guard(lambda n=n: self.go(n)), self.compact) for n in names]
        items.append(self.menu_item("Đăng xuất", ft.Icons.LOGOUT, False, self.guard(self.ask_sign_out),
                                    self.compact))
        return ft.Container(ft.Column(items, spacing=2, scroll=ft.ScrollMode.AUTO,
                                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                            width=68 if self.compact else 220, padding=6)

    def bottom_nav(self, current: str) -> ft.Control:
        """Điện thoại: 3 mục hay dùng và nút Menu."""
        names = [*PHONE_TABS, "Menu"]

        def pick(e):
            chosen = names[e.control.selected_index]
            if chosen == "Menu":
                self.open_menu()
            else:
                self.go(chosen)

        icons = [self.views[n].icon for n in PHONE_TABS] + [ft.Icons.MENU]
        return ft.NavigationBar(
            selected_index=names.index(current) if current in names else len(names) - 1,
            destinations=[ft.NavigationBarDestination(icon=i, label=n) for n, i in zip(names, icons)],
            on_change=self.guard_event(pick))

    def open_menu(self):
        def choose(name):
            self.close(box)
            self.go(name)

        items = [self.menu_item(n, self.views[n].icon, n == self.current, self.guard(lambda n=n: choose(n)))
                 for _, names in MENU for n in names if n in self.views]
        items.append(self.menu_item("Đăng xuất", ft.Icons.LOGOUT, False, self.guard(self.ask_sign_out)))
        box = self.dialog("Chức năng", items, width=360)


def main(page: ft.Page):
    ShopApp(page, get_services())
