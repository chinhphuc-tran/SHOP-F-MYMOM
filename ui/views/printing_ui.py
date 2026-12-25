"""Hộp thoại xem trước và in phiếu."""
import flet as ft

from config import EXPORT_DIR
from services import AppError, printing, vietqr


def print_dialog(ui, doc: printing.Document, name: str, order=None, debt=None):
    """Xem trước và chọn cách in. Với hóa đơn (order) có công tắc in kèm mã QR."""
    async def export(kind):
        renderer = printing.RENDERERS[kind]
        path = await ui.save_file(f"{name}.{renderer.extension}", renderer.render(doc))
        if path and kind == "html":
            await ui.page_launch(path)

    def system_print():
        if ui.page.web or ui.page.platform.is_mobile():
            raise AppError("Trên web/mobile: hãy tải HTML hoặc PDF rồi in từ thiết bị.")
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = EXPORT_DIR / f"{name}.pdf"
        path.write_bytes(printing.RENDERERS["pdf"].render(doc))
        printing.print_with_system(str(path))
        ui.toast("Đã gửi tới máy in mặc định.")

    def thermal():
        printing.send_to_network_printer(printing.RENDERERS["escpos"].render(doc),
                                         ui.s.settings.get("printer_host"),
                                         int(ui.s.settings.get("printer_port")))
        ui.toast("Đã gửi tới máy in nhiệt.")

    buttons = ft.Row([
        ft.FilledButton("In nhanh (HTML)", icon=ft.Icons.PRINT, on_click=ui.guard(lambda: export("html"))),
        ft.OutlinedButton("PDF", on_click=ui.guard(lambda: export("pdf"))),
        ft.OutlinedButton("Máy in mặc định", on_click=ui.guard(system_print)),
        ft.OutlinedButton("Máy in nhiệt", on_click=ui.guard(thermal)),
        ft.OutlinedButton("File ESC/POS", on_click=ui.guard(lambda: export("escpos")))], wrap=True)

    preview = [ft.Text(x, text_align=ft.TextAlign.CENTER) for x in [*doc.header, doc.title]]
    preview += [ft.Text(x, size=12) for x in doc.info]
    preview += [ft.Text(f"{n}\n  {q} × {p} = {t}", size=12) for n, q, p, t in doc.lines]
    preview += [ft.Text(f"{a}: {b}", weight=ft.FontWeight.BOLD) for a, b in doc.totals]
    qr_area = ft.Column(horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    def show_qr():
        qr_area.controls = [ft.Image(src=vietqr.png(doc.qr), width=190, height=190),
                            *[ft.Text(x, size=12) for x in doc.qr_caption]] if doc.qr else []

    switch = []
    if order and order["status"] == "active":
        configured = bool(ui.s.settings.get("bank_account"))
        # Mặc định bật khi còn phải thu qua ngân hàng; đơn tiền mặt đã thu thì tắt để tránh trả hai lần.
        on = order["payment_method"] != "cash" and printing.add_qr(doc, order, ui.s.settings, debt)

        def toggle(e):
            doc.qr, doc.qr_caption = "", []
            if e.control.value and not printing.add_qr(doc, order, ui.s.settings, debt):
                e.control.value = False
                ui.toast("Đơn này không còn số tiền phải thu.", True)
            show_qr()
            ui.page.update()
        switch = [ft.Switch(label="In kèm mã QR chuyển khoản" if configured
                            else "Chưa cấu hình tài khoản ngân hàng", value=on, disabled=not configured,
                            on_change=toggle)]
    show_qr()
    ui.dialog("In phiếu", [buttons, *switch, *preview, qr_area], width=520)


def show_order(ui, order_id):
    order = ui.s.sales.get(order_id)
    debt = ui.s.customers.debt(order["customer_id"]) if order["customer_id"] else None
    print_dialog(ui, printing.order_document(order, ui.s.settings, debt), order["code"], order, debt)
