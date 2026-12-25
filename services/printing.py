"""In phiếu: HTML, PDF, ESC/POS. Một mô hình Document, nhiều Renderer (đa hình)."""
import base64
import html
import io
import os
import socket
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from config import FONT_DIR

from . import vietqr
from .validators import AppError, fold, vnd


@dataclass
class Document:
    title: str
    header: list[str]
    info: list[str]
    lines: list[tuple]  # (tên, số lượng, đơn giá, thành tiền)
    totals: list[tuple] = field(default_factory=list)  # (nhãn, giá trị)
    footer: str = "Cảm ơn quý khách!"
    columns: tuple = ("Hàng", "SL", "Đơn giá", "Thành tiền")
    qr: str = ""  # chuỗi VietQR
    qr_caption: list[str] = field(default_factory=list)


def _header(settings) -> list[str]:
    return [x for x in (settings.get("shop_name"), settings.get("shop_address"), settings.get("shop_phone")) if x]


def order_document(order: dict, settings, debt: int | None = None) -> Document:
    info = [f"Số: {order['code']}", f"Ngày: {order['created_at']}", f"Người bán: {order['seller']}"]
    if order["customer"]:
        info.append(f"Khách: {order['customer']} {order['phone']}")
        if order["address"]:
            info.append(f"Địa chỉ: {order['address']}")
    totals = [("Tiền hàng", vnd(order["subtotal"])), ("Chiết khấu", vnd(order["discount"])),
              ("Thuế", vnd(order["tax"])), ("TỔNG CỘNG", vnd(order["total"])),
              ("Đã trả", vnd(order["paid"]))]
    if debt is not None:
        totals.append(("Tổng nợ hiện tại", vnd(debt)))
    title = "HÓA ĐƠN BÁN HÀNG" + (" (ĐÃ HỦY)" if order["status"] == "cancelled" else "")
    lines = [(i["name"], i["qty"], vnd(i["price"]), vnd(i["qty"] * i["price"])) for i in order["items"]]
    return Document(title, _header(settings), info, lines, totals)


def due_amount(order: dict, debt: int | None) -> int:
    """Số tiền nên ghi vào QR: đơn ghi nợ chỉ còn phần chưa trả (không vượt nợ hiện tại)."""
    if order["payment_method"] != "debt":
        return order["total"]
    owed = order["total"] - order["paid"]
    return max(0, owed if debt is None else min(owed, debt))


def add_qr(doc: Document, order: dict, settings, debt: int | None = None) -> bool:
    """Gắn QR chuyển khoản vào hóa đơn. Trả False nếu không có gì để thu hoặc chưa có tài khoản."""
    amount = due_amount(order, debt)
    if order["status"] != "active" or not amount:
        return False
    found = vietqr.for_shop(settings, amount, order["code"])
    if not found:
        return False
    doc.qr, doc.qr_caption = found
    return True


def return_document(ret: dict, settings) -> Document:
    info = [f"Số: {ret['code']}", f"Đơn gốc: {ret['order_code']}", f"Ngày: {ret['created_at']}",
            f"Người lập: {ret['staff']}", f"Lý do: {ret['reason']}"]
    lines = [(f"{i['name']} ({'còn bán' if i['condition'] == 'sellable' else 'hỏng'})", i["qty"],
              vnd(i["price"]), vnd(i["refund"])) for i in ret["items"]]
    totals = [("Giá trị trả", vnd(ret["refund_total"])), ("Cấn trừ nợ", vnd(ret["debt_offset"])),
              ("Hoàn tiền", vnd(ret["cash_refund"]))]
    if ret["exchange_code"]:
        totals.append((f"Đơn đổi {ret['exchange_code']}", vnd(ret["exchange_total"])))
    return Document("PHIẾU ĐỔI / TRẢ HÀNG", _header(settings), info, lines, totals)


class Renderer(ABC):
    extension = ""

    @abstractmethod
    def render(self, doc: Document) -> bytes: ...


class HtmlRenderer(Renderer):
    extension = "html"

    def render(self, doc):
        e = lambda x: html.escape(str(x))
        rows = "".join(f"<tr><td>{e(n)}<br><small>{e(q)} × {e(p)}</small></td><td class=r>{e(t)}</td></tr>"
                       for n, q, p, t in doc.lines)
        totals = "".join(f"<tr><td>{e(a)}</td><td class=r>{e(b)}</td></tr>" for a, b in doc.totals)
        head = "".join(f"<div>{e(x)}</div>" for x in doc.header)
        info = "".join(f"<div>{e(x)}</div>" for x in doc.info)
        qr = ""
        if doc.qr:
            image = base64.b64encode(vietqr.png(doc.qr)).decode()
            caption = "".join(f"<div>{e(x)}</div>" for x in doc.qr_caption)
            qr = (f"<div class=c><p><b>Quét để chuyển khoản</b></p><img alt=QR style='width:48mm' "
                  f"src='data:image/png;base64,{image}'>{caption}<small>Bỏ qua nếu đã thanh toán.</small></div>")
        return f"""<!doctype html><html lang="vi"><meta charset="utf-8"><title>{e(doc.title)}</title>
<style>@page{{margin:4mm}}body{{font:13px sans-serif;max-width:76mm;margin:auto}}
.c{{text-align:center}}.r{{text-align:right;white-space:nowrap}}table{{width:100%;border-collapse:collapse}}
td{{padding:3px 0;border-bottom:1px dashed #999;vertical-align:top}}</style>
<body onload="window.print()"><div class=c>{head}<h3>{e(doc.title)}</h3></div>{info}
<table>{rows}</table><table>{totals}</table>{qr}<p class=c>{e(doc.footer)}</p></body></html>""".encode()


class PdfRenderer(Renderer):
    extension = "pdf"

    def render(self, doc):
        from reportlab.lib.pagesizes import A5
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        font = register_font()
        base = ParagraphStyle("b", fontName=font, fontSize=9, leading=12)
        center = ParagraphStyle("c", parent=base, alignment=1)
        title = ParagraphStyle("t", parent=center, fontSize=13, leading=18)
        p = lambda text, style=base: Paragraph(html.escape(str(text)), style)
        grid = TableStyle([("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.3, "#999999"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("ALIGN", (1, 0), (-1, -1), "RIGHT")])
        story = [p(x, center) for x in doc.header] + [p(doc.title, title)] + [p(x) for x in doc.info]
        story += [Spacer(1, 8), Table([list(doc.columns)] +
                                      [[p(n), q, pr, t] for n, q, pr, t in doc.lines],
                                      colWidths=[160, 30, 75, 80], style=grid, repeatRows=1)]
        if doc.totals:
            story += [Spacer(1, 8), Table(doc.totals, colWidths=[245, 100], style=grid)]
        if doc.qr:
            story += [Spacer(1, 8), p("Quét để chuyển khoản (bỏ qua nếu đã thanh toán)", center),
                      Image(io.BytesIO(vietqr.png(doc.qr)), width=130, height=130)]
            story += [p(x, center) for x in doc.qr_caption]
        story += [Spacer(1, 10), p(doc.footer, center)]
        out = io.BytesIO()
        SimpleDocTemplate(out, pagesize=A5, leftMargin=30, rightMargin=30, topMargin=30,
                          bottomMargin=30).build(story)
        return out.getvalue()


def register_font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    path = FONT_DIR / "DejaVuSans.ttf"
    if not path.exists():
        raise AppError("Thiếu font assets/fonts/DejaVuSans.ttf để xuất PDF tiếng Việt.")
    if "VN" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("VN", str(path)))
    return "VN"


class EscPosRenderer(Renderer):
    """Máy in nhiệt 80mm (42 cột). In không dấu để chạy được trên mọi bảng mã máy in."""
    extension = "bin"
    WIDTH = 42

    def render(self, doc):
        def plain(text):
            text = str(text).replace("đ", "d").replace("Đ", "D")
            keep = "".join(ch.upper() if src.isupper() else ch for src, ch in zip(text, fold(text)))
            return keep.encode("ascii", "replace")

        def pair(left, right):
            left, right = str(left), str(right)
            room = self.WIDTH - len(right) - 1
            return plain(left[:room].ljust(room) + " " + right) + b"\n"

        out = bytearray(b"\x1b@\x1ba\x01")  # khởi tạo, căn giữa
        for line in [*doc.header, "", doc.title]:
            out += plain(line) + b"\n"
        out += b"\x1ba\x00"
        for line in doc.info:
            out += plain(line) + b"\n"
        out += b"-" * self.WIDTH + b"\n"
        for name, qty, price, total in doc.lines:
            out += plain(name) + b"\n" + pair(f"  {qty} x {price}", total)
        out += b"-" * self.WIDTH + b"\n"
        for label, value in doc.totals:
            out += pair(label, value)
        if doc.qr:
            data = doc.qr.encode("ascii")
            out += b"\x1ba\x01" + plain("Quet de chuyen khoan") + b"\n"
            out += b"\x1d(k\x04\x001A2\x00"                 # QR model 2
            out += b"\x1d(k\x03\x001C\x06"                    # cỡ điểm
            out += b"\x1d(k\x03\x001E1"                        # sửa lỗi mức M
            out += b"\x1d(k" + (len(data) + 3).to_bytes(2, "little") + b"1P0" + data
            out += b"\x1d(k\x03\x001Q0\n"                     # in
            for line in doc.qr_caption:
                out += plain(line) + b"\n"
        out += b"\x1ba\x01" + plain(doc.footer) + b"\n\n\n\n\x1dV\x00"  # cắt giấy
        return bytes(out)


RENDERERS = {"html": HtmlRenderer(), "pdf": PdfRenderer(), "escpos": EscPosRenderer()}


def send_to_network_printer(data: bytes, host: str, port: int) -> None:
    if not host:
        raise AppError("Chưa cấu hình IP máy in nhiệt (mục Dữ liệu & Cài đặt).")
    try:
        with socket.create_connection((host, port), timeout=5) as conn:
            conn.sendall(data)
    except OSError as err:
        raise AppError(f"Không kết nối được máy in {host}:{port} ({err}).") from None


def print_with_system(path: str) -> None:
    """Gửi file PDF tới máy in mặc định của máy đang chạy ứng dụng."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(path, "print")  # type: ignore[attr-defined]
        else:
            subprocess.run(["lp", path], check=True, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as err:
        raise AppError(f"Không gửi được tới máy in mặc định ({err}). Hãy lưu file rồi in thủ công.") from None
