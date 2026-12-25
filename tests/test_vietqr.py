"""Mã QR chuyển khoản và quyền cấu hình tài khoản ngân hàng."""
import pytest

from models import CartLine
from services import AppError, PermissionDenied, printing, vietqr

BANK = {"bank_bin": "970436", "bank_account": "0123456789", "bank_holder": "Nguyễn Văn Đức"}


def test_crc_standard_check_value():
    assert vietqr.crc16("123456789") == "29B1"


def test_payload_layout():
    data = vietqr.payload("970436", "0123456789", 50000, "HD000001")
    assert data.startswith("000201010212")
    assert "0010A0000007270124" "0006970436" "01100123456789" "0208QRIBFTTA" in data
    assert "540550000" in data and "62120808HD000001" in data
    assert data[-4:] == vietqr.crc16(data[:-4])
    assert vietqr.payload("970436", "0123456789").startswith("000201010211")


def test_admin_saves_bank_staff_cannot(s, admin, staff):
    with pytest.raises(PermissionDenied):
        s.settings.save(staff, BANK)
    s.settings.save(admin, BANK)
    assert s.settings.get("bank_holder") == "NGUYEN VAN DUC"
    s.settings.save(staff, {**BANK, "shop_name": "Tiệm"})  # giá trị không đổi thì không chặn
    with pytest.raises(PermissionDenied):
        s.settings.save(staff, {"bank_account": "999999999"})


@pytest.mark.parametrize("change", [{"bank_account": "12"}, {"bank_account": "so tai khoan!"},
                                    {"bank_bin": "000000"}, {"bank_holder": ""}])
def test_bank_invalid(s, admin, change):
    with pytest.raises(AppError):
        s.settings.save(admin, {**BANK, **change})


def test_invoice_qr(s, admin, product, customer):
    cash = s.sales.get(s.sales.save_order(admin, [CartLine(product, 2, 25000)]))
    doc = printing.order_document(cash, s.settings)
    assert not printing.add_qr(doc, cash, s.settings)  # chưa cấu hình
    s.settings.save(admin, BANK)
    assert printing.add_qr(doc, cash, s.settings) and "540550000" in doc.qr
    assert b"data:image/png;base64," in printing.HtmlRenderer().render(doc)
    assert doc.qr.encode() in printing.EscPosRenderer().render(doc)
    assert printing.PdfRenderer().render(doc).startswith(b"%PDF")
    debt = s.sales.get(s.sales.save_order(admin, [CartLine(product, 2, 25000)], payment="debt",
                                          customer_id=customer, paid=20000))
    assert printing.due_amount(debt, s.customers.debt(customer)) == 30000
    assert printing.due_amount(debt, 0) == 0
