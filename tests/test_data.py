"""Sao lưu, import, chứng từ, bản nháp, API cache, in ấn, xuất file."""
import urllib.error

import pytest

from models import CartLine
from services import AppError, printing, reports
from services.external import ExchangeRateService


def test_backup_restore(s, admin, product):
    name = s.backup.backup(admin)
    s.catalog.save_product(admin, {"name": "Sau sao lưu", "retail_price": 1})
    s.backup.restore(admin, name)
    assert s.catalog.search()[1] == 1
    assert s.db.scalar("PRAGMA journal_mode") == "wal"


def test_restore_rejects_bad_file(s, admin):
    s.backup.folder.mkdir(exist_ok=True)
    (s.backup.folder / "hong.db").write_text("không phải CSDL " * 100)
    with pytest.raises(AppError):
        s.backup.restore(admin, "hong.db")
    with pytest.raises(AppError):
        s.backup.restore(admin, "../khong-co.db")


def test_reset_sample_twice_keeps_users_and_audit(s, admin):
    s.backup.reset_sample(admin)
    s.backup.reset_sample(admin)
    assert s.catalog.search()[1] == 6
    assert s.db.scalar("SELECT COUNT(*) FROM users") == 1
    assert s.db.query("PRAGMA foreign_key_check") == []


def test_import_csv_and_all_or_nothing(s, admin):
    good = "name,category,retail_price,cost_price,stock\nSữa,Đồ uống > Sữa,26000,20000,5\n"
    assert s.imports.import_file(admin, "products", "a.csv", good.encode("utf-8-sig")) == 1
    bad = "name,retail_price\nA,100\nB,-5\n"
    with pytest.raises(AppError, match="Dòng 3"):
        s.imports.import_file(admin, "products", "b.csv", bad.encode())
    assert s.catalog.search()[1] == 1


def test_import_xlsx_customers(s, admin):
    data = reports.to_xlsx([["name", "phone", "opening_debt"], ["Chị Lan", 901234567, 150000]])
    s.imports.import_file(admin, "customers", "kh.xlsx", data)
    row = s.customers.search()[0]
    assert (row["phone"], row["debt"]) == ("0901234567", 150000)


@pytest.mark.parametrize("name,data", [("a.txt", b"x"), ("a.xlsx", b"rac"), ("a.csv", b""),
                                       ("a.csv", b"ten\nx\n")])
def test_import_bad_files(s, admin, name, data):
    with pytest.raises(AppError):
        s.imports.import_file(admin, "products", name, data)


def test_attachments(s, admin):
    aid = s.attachments.add(admin, "so-no.jpg", b"\xff\xd8anh", "sổ giấy 2025")
    assert bytes(s.attachments.get(aid)["data"]) == b"\xff\xd8anh"
    for name, data in (("a.exe", b"x"), ("a.png", b""), ("a.png", b"0" * (5 * 1024 * 1024 + 1))):
        with pytest.raises(AppError):
            s.attachments.add(admin, name, data)


def test_drafts_are_per_user(s, admin, staff):
    s.drafts.save(admin, "pos", {"a": 1})
    s.drafts.save(admin, "pos", {"a": 2})
    assert s.drafts.load(admin, "pos") == {"a": 2}
    assert s.drafts.load(staff, "pos") is None
    s.drafts.clear(admin, "pos")
    assert s.drafts.load(admin, "pos") is None


def test_exchange_rate_cache_and_offline(s):
    api = ExchangeRateService(s.db, lambda url: {"rates": {"VND": 26000, "USD": 1, "EUR": 0.9}})
    assert api.rates()["source"] == "api"
    assert api.rates()["source"] == "cache"

    def offline(url):
        raise urllib.error.URLError("mất mạng")

    api.fetcher = offline
    stale = api.rates(force=True)
    assert stale["source"] == "stale" and stale["vnd_per"]["USD"] == 26000
    s.db.execute("DELETE FROM api_cache")
    with pytest.raises(AppError):
        api.rates()


@pytest.mark.parametrize("kind,magic", [("html", b"<!doctype"), ("pdf", b"%PDF"), ("escpos", b"\x1b@")])
def test_receipts(s, admin, product, kind, magic):
    oid = s.sales.save_order(admin, [CartLine(product, 1, 25000)])
    doc = printing.order_document(s.sales.get(oid), s.settings)
    assert printing.RENDERERS[kind].render(doc).startswith(magic)


def test_html_and_csv_are_escaped():
    doc = printing.Document("<x>", [], [], [("<script>", 1, "1", "1")])
    assert b"<script>" not in printing.HtmlRenderer().render(doc)
    assert b"'=1+1" in reports.to_csv([["=1+1"]])


def test_printer_not_configured():
    with pytest.raises(AppError):
        printing.send_to_network_printer(b"x", "", 9100)
