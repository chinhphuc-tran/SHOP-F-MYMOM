"""Thành phần dùng chung: lớp View trừu tượng, bảng, hộp thoại, form tự lưu nháp."""
import asyncio
import logging
import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass

import flet as ft

from config import DRAFT_DEBOUNCE_SECONDS, EXPORT_DIR
from services import AppError

log = logging.getLogger("shop")


@dataclass
class Field:
    key: str
    label: str
    value: str = ""
    options: list | None = None  # [(giá trị, nhãn)]
    password: bool = False
    multiline: bool = False


def dropdown(label, options, value=None, on_change=None, **kw) -> ft.Dropdown:
    return ft.Dropdown(label=label, value=None if value is None else str(value), on_select=on_change,
                       options=[ft.DropdownOption(key=str(k), text=t) for k, t in options], **kw)


class CategoryFilter:
    """Hai ô lọc liên kết: nhà cung cấp, rồi nhóm hàng (gồm cả nhóm con) của nhà cung cấp đó."""

    def __init__(self, ui, on_change, **kw):
        self.ui, self.catalog, self.on_change = ui, ui.s.catalog, on_change
        self.supplier = dropdown("Nhà cung cấp", [], "0", ui.guard(self._pick_supplier), dense=True, **kw)
        self.group = dropdown("Nhóm hàng", [], "0", ui.guard(on_change), dense=True, **kw)
        self.reload()

    @property
    def value(self) -> int | None:
        """Mã nhóm cần lọc: nhóm đang chọn, nếu không thì cả nhà cung cấp."""
        return int(self.group.value or 0) or int(self.supplier.value or 0) or None

    def reload(self):
        """Nạp lại danh sách, giữ lựa chọn nếu còn tồn tại."""
        self._fill(self.supplier, "Tất cả",
                   [(c["id"], c["path"]) for c in self.catalog.suppliers()])
        self._fill_groups()

    def _fill_groups(self):
        groups = self.catalog.groups(int(self.supplier.value or 0) or None)
        self._fill(self.group, "Tất cả nhóm", [(c["id"], c["label"]) for c in groups])

    @staticmethod
    def _fill(box, first, options):
        options = [("0", first)] + [(str(k), t) for k, t in options]
        box.options = [ft.DropdownOption(key=k, text=t) for k, t in options]
        if box.value not in {k for k, _ in options}:
            box.value = "0"

    def _pick_supplier(self):
        self.group.value = "0"
        self._fill_groups()
        self.on_change()
        self.ui.page.update()


def title(text: str) -> ft.Text:
    return ft.Text(text, size=20, weight=ft.FontWeight.BOLD)


def table(headers: list[str], rows: list[list], numeric: tuple = ()) -> ft.Control:
    """DataTable cuộn ngang để không tràn trên màn hình hẹp. Ô là str hoặc Control."""
    if not rows:
        return ft.Container(ft.Text("Chưa có dữ liệu.", italic=True), padding=16)
    cell = lambda c: ft.DataCell(c if isinstance(c, ft.Control) else ft.Text(str(c)))
    grid = ft.DataTable(
        columns=[ft.DataColumn(ft.Text(h, weight=ft.FontWeight.BOLD), numeric=i in numeric)
                 for i, h in enumerate(headers)],
        rows=[ft.DataRow(cells=[cell(c) for c in r]) for r in rows], column_spacing=24)
    return ft.Row([grid], scroll=ft.ScrollMode.AUTO)


def icon_button(icon, tip, handler) -> ft.IconButton:
    return ft.IconButton(icon=icon, tooltip=tip, on_click=handler)


def row_menu(items: list[tuple]) -> ft.PopupMenuButton:
    """Menu thao tác có chữ: [(nhãn, icon, handler)]."""
    return ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, tooltip="Thao tác khác", items=[
        ft.PopupMenuItem(content=ft.Text(label), icon=icon, on_click=handler) for label, icon, handler in items])


def segmented(options, value, on_pick) -> ft.SegmentedButton:
    """Chọn một trong vài phương án; on_pick nhận sự kiện đổi lựa chọn."""
    return ft.SegmentedButton(
        selected=[value], show_selected_icon=False, on_change=on_pick,
        segments=[ft.Segment(value=k, label=ft.Text(t)) for k, t in options])


class UI:
    """Tiện ích gắn với một phiên (page): thông báo, hộp thoại, lưu file, bắt lỗi."""

    def __init__(self, page: ft.Page, services):
        self.page, self.s = page, services
        self.user = None
        self.picker = ft.FilePicker()
        self._draft_seq: dict[str, int] = {}
        self._stack: list[ft.AlertDialog] = []  # hộp thoại đang mở (không gồm SnackBar)

    def toast(self, message: str, error: bool = False) -> None:
        self.page.show_dialog(ft.SnackBar(ft.Text(message, color=ft.Colors.WHITE),
                                          bgcolor=ft.Colors.RED_700 if error else ft.Colors.GREEN_700))

    def guard(self, action):
        """Bọc handler: hiển thị lỗi nghiệp vụ / CSDL rõ ràng."""
        async def handler(event=None):
            try:
                result = action()
                if asyncio.iscoroutine(result):
                    await result
            except AppError as err:
                self.toast(str(err), True)
            except sqlite3.IntegrityError as err:
                self.toast(f"Dữ liệu trùng hoặc vi phạm ràng buộc: {err}", True)
            except sqlite3.OperationalError as err:
                log.exception("Lỗi CSDL")
                self.toast(f"CSDL đang bận hoặc lỗi, thử lại: {err}", True)
            except OSError as err:
                self.toast(f"Lỗi đọc/ghi file: {err}", True)
            self.page.update()
        return handler

    def guard_value(self, action):
        """Như guard, cho SegmentedButton: truyền giá trị đang chọn vào action."""
        async def handler(event):
            await self.guard(lambda: action(event.control.selected[0]))()
        return handler

    def guard_event(self, action):
        """Như guard nhưng truyền sự kiện cho action."""
        async def handler(event):
            await self.guard(lambda: action(event))()
        return handler

    def close(self, box: ft.AlertDialog | None = None) -> None:
        """Đóng đúng hộp thoại: page.pop_dialog() có thể đóng nhầm thông báo vừa hiện."""
        box = box or (self._stack[-1] if self._stack else None)
        if box in self._stack:
            self._stack.remove(box)
            box.open = False
            self.page.update()

    def _open(self, box: ft.AlertDialog) -> ft.AlertDialog:
        self._stack.append(box)
        self.page.show_dialog(box)
        return box

    def dialog(self, heading: str, controls: list, actions: list | None = None, width: int = 640):
        screen = self.page.width or 800
        box = ft.AlertDialog(
            modal=True, title=ft.Text(heading), scrollable=True, inset_padding=12,
            content=ft.Container(ft.Column(controls, tight=True, spacing=10,
                                           horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                                 width=min(width, screen - 40)),
            actions=[ft.TextButton("Đóng", on_click=lambda e: self.close()), *(actions or [])])
        return self._open(box)

    def confirm(self, message: str, action) -> None:
        def yes():
            self.close(box)
            return action()
        box = self._open(ft.AlertDialog(
            modal=True, title=ft.Text("Xác nhận"), content=ft.Text(message),
            actions=[ft.TextButton("Không", on_click=lambda e: self.close(box)),
                     ft.FilledButton("Đồng ý", on_click=self.guard(yes))]))

    # ----- Bản nháp (debounce) -----
    def autosave(self, kind: str, snapshot) -> None:
        """Lưu nháp vào bảng drafts sau khi ngừng gõ một khoảng ngắn."""
        seq = self._draft_seq[kind] = self._draft_seq.get(kind, 0) + 1
        user = self.user

        async def later():
            await asyncio.sleep(DRAFT_DEBOUNCE_SECONDS)
            if self._draft_seq.get(kind) == seq and self.user is user and user:
                try:
                    self.s.drafts.save(user, kind, snapshot())
                except (AppError, sqlite3.Error):
                    log.exception("Không lưu được bản nháp")
        self.page.run_task(later)

    def drop_draft(self, kind: str) -> None:
        self._draft_seq[kind] = self._draft_seq.get(kind, 0) + 1
        self.s.drafts.clear(self.user, kind)

    def form(self, heading: str, fields: list[Field], submit, draft: str | None = None,
             extra: list | None = None) -> None:
        """Form chung. submit(dict) ném AppError nếu sai; hộp thoại giữ nguyên để sửa."""
        saved = (self.s.drafts.load(self.user, draft) if draft else None) or {}
        inputs = {}
        snapshot = lambda: {k: c.value for k, c in inputs.items()}
        changed = lambda e: self.autosave(draft, snapshot) if draft else None
        for f in fields:
            value = saved.get(f.key, f.value)
            if f.options is not None:
                valid = {str(k) for k, _ in f.options}
                value = value if str(value) in valid else f.value
                inputs[f.key] = dropdown(f.label, f.options, value, changed, expand=False)
            else:
                inputs[f.key] = ft.TextField(
                    label=f.label, value=str(value or ""), password=f.password, can_reveal_password=f.password,
                    multiline=f.multiline, on_change=changed)

        def save():
            submit(snapshot())
            if draft:
                self.drop_draft(draft)
            self.close(box)

        notes = [ft.Text("Đã khôi phục bản nháp chưa lưu.", italic=True)] if saved else []
        actions = [ft.FilledButton("Lưu", on_click=self.guard(save))]
        if draft:
            def discard():
                self.drop_draft(draft)
                self.close(box)
            actions.insert(0, ft.TextButton("Bỏ nháp", on_click=self.guard(discard)))
        box = self.dialog(heading, [*notes, *inputs.values(), *(extra or [])], actions, width=480)

    # ----- File -----
    async def save_file(self, name: str, data: bytes) -> str | None:
        """Web/mobile: tải về. Desktop: ghi vào thư mục exports."""
        if self.page.web or self.page.platform.is_mobile():
            await self.picker.save_file(file_name=name, src_bytes=data)
            return None
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = EXPORT_DIR / name
        path.write_bytes(data)
        self.toast(f"Đã lưu: exports/{name}")
        return str(path)

    async def pick_file(self, extensions: list[str]):
        files = await self.picker.pick_files(
            file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=extensions, with_data=True)
        if not files:
            return None
        chosen = files[0]
        data = chosen.bytes
        if data is None and chosen.path:
            with open(chosen.path, "rb") as handle:
                data = handle.read()
        if data is None:
            raise AppError("Không đọc được nội dung file.")
        return chosen.name, data


class BaseView(ABC):
    """Mỗi màn hình kế thừa lớp này; refresh() vẽ lại dữ liệu mới nhất từ CSDL."""
    name = ""
    icon = ft.Icons.CIRCLE

    def __init__(self, ui: UI):
        self.ui, self.s = ui, ui.s
        self.body = ft.Column(spacing=12)

    @property
    def user(self):
        return self.ui.user

    def toolbar(self) -> list[ft.Control]:
        return []

    @abstractmethod
    def content(self) -> list[ft.Control]: ...

    def refresh(self) -> None:
        self.body.controls = self.content()
        self.ui.page.update()

    def build(self) -> ft.Control:
        tools = self.toolbar()
        self.body.controls = self.content()
        head = [title(self.name)]
        if tools:
            head.append(ft.Row(tools, wrap=True, spacing=8, run_spacing=8))
        return ft.Column([*head, self.body], scroll=ft.ScrollMode.AUTO, expand=True, spacing=12,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def search_box(self, label: str) -> ft.TextField:
        return ft.TextField(label=label, prefix_icon=ft.Icons.SEARCH, width=300, dense=True,
                            on_change=self.ui.guard(self.refresh))

    def button(self, text, handler, icon=None, primary=False):
        cls = ft.FilledButton if primary else ft.OutlinedButton
        return cls(text, icon=icon, on_click=self.ui.guard(handler))

    def done(self, message: str) -> None:
        self.ui.toast(message)
        self.refresh()
