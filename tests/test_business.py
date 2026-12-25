"""Sản phẩm, bán hàng, đổi trả, công nợ, khấu hao, báo cáo."""
from datetime import date

import pytest

from models import CartLine, ReturnLine
from services import AppError

TODAY = date.today().isoformat()


def stock(s, pid):
    return s.catalog.repo.products.get(pid)["stock"]


def sell(s, user, pid, qty=2, **kw):
    return s.sales.save_order(user, [CartLine(pid, qty, 25000)], **kw)


def test_auto_code_and_duplicate(s, admin, product):
    other = s.catalog.save_product(admin, {"name": "Muối", "retail_price": 5000})
    assert s.catalog.repo.products.get(other)["code"] == "SP000002"
    with pytest.raises(AppError, match="đã tồn tại"):
        s.catalog.save_product(admin, {"code": "sp000001", "name": "Trùng", "retail_price": 1})


@pytest.mark.parametrize("data", [
    {"name": "", "retail_price": 1}, {"name": "A", "retail_price": -1},
    {"name": "A", "retail_price": "abc"}, {"name": "A", "retail_price": 1, "category_id": 999}])
def test_product_invalid(s, admin, data):
    with pytest.raises(AppError):
        s.catalog.save_product(admin, data)


def test_search_without_accents_and_category_tree(s, admin):
    leaf = s.catalog.ensure_category_path(admin, "Thực phẩm > Gia vị")
    root = s.catalog.categories()[0]["id"]
    s.catalog.save_product(admin, {"name": "Đường phèn", "retail_price": 1, "category_id": leaf})
    assert s.catalog.search("duong")[1] == 1
    assert s.catalog.search(category_id=root)[1] == 1
    assert s.catalog.search(state="out")[1] == 1


def test_receive_average_cost(s, admin, product):
    s.catalog.receive(admin, product, 10, 20000)
    row = s.catalog.repo.products.get(product)
    assert (row["stock"], row["cost_price"]) == (20, 19000)
    assert s.finance.balances()["cash"] == -200000


def test_stocktake_shortage_is_cost(s, admin, product):
    assert s.catalog.stocktake(admin, product, 8) == -2
    assert s.reports.summary(TODAY, TODAY)["depreciation"] == 36000


def test_retail_sale(s, staff, product):
    oid = sell(s, staff, product, discount=5000)
    order = s.sales.get(oid)
    assert (order["total"], order["paid"], order["code"]) == (45000, 45000, "HD000001")
    assert stock(s, product) == 8 and s.finance.balances()["cash"] == 45000


def test_oversell_rolls_back_everything(s, admin, product):
    with pytest.raises(AppError, match="chỉ còn"):
        s.sales.save_order(admin, [CartLine(product, 1, 25000), CartLine(product, 10, 25000)])
    assert stock(s, product) == 10
    assert s.sales.search() == [] and s.finance.balances()["cash"] == 0


@pytest.mark.parametrize("kw", [{"payment": "debt"}, {"sale_type": "wholesale"}, {"discount": 10**9}])
def test_sale_invalid(s, admin, product, kw):
    with pytest.raises(AppError):
        sell(s, admin, product, **kw)


def test_empty_and_zero_quantity(s, admin, product):
    for lines in ([], [CartLine(product, 0, 1)]):
        with pytest.raises(AppError):
            s.sales.save_order(admin, lines)


def test_sell_exact_stock_boundary(s, admin, product):
    sell(s, admin, product, qty=10)
    assert stock(s, product) == 0


def test_debt_partial_payment(s, admin, product, customer):
    sell(s, admin, product, payment="debt", customer_id=customer, paid=10000)
    assert s.customers.debt(customer) == 40000
    s.customers.pay_debt(admin, customer, 15000)
    assert s.customers.debt(customer) == 25000
    with pytest.raises(AppError):
        s.customers.pay_debt(admin, customer, 25001)


def test_edit_order_reverses_old_effects(s, admin, product, customer):
    oid = sell(s, admin, product, qty=4, payment="debt", customer_id=customer)
    sell(s, admin, product, qty=1, order_id=oid, payment="cash", customer_id=customer)
    assert stock(s, product) == 9
    assert s.customers.debt(customer) == 0
    assert s.finance.balances()["cash"] == 25000


def test_cannot_edit_below_paid_debt(s, admin, product, customer):
    oid = sell(s, admin, product, qty=4, payment="debt", customer_id=customer)
    s.customers.pay_debt(admin, customer, 100000)
    with pytest.raises(AppError):
        sell(s, admin, product, qty=1, order_id=oid, payment="debt", customer_id=customer)
    assert stock(s, product) == 6


def test_cancel_and_attach_customer(s, admin, product, customer):
    oid = sell(s, admin, product)
    s.sales.attach_customer(admin, oid, customer)
    s.sales.cancel_order(admin, oid)
    assert stock(s, product) == 10 and s.finance.balances()["cash"] == 0
    with pytest.raises(AppError):
        s.sales.cancel_order(admin, oid)


def test_return_good_and_damaged(s, staff, product):
    oid = sell(s, staff, product, qty=4)
    item = s.sales.items(oid)[0]["id"]
    s.returns.save_return(staff, oid, [ReturnLine(item, 1, "sellable")], "nhầm loại")
    assert stock(s, product) == 7
    s.returns.save_return(staff, oid, [ReturnLine(item, 1, "damaged")], "rách bao")
    assert stock(s, product) == 7
    assert [d["kind"] for d in s.depreciation.entries()] == ["damaged"]
    report = s.reports.summary(TODAY, TODAY)
    assert (report["revenue"], report["cogs"], report["depreciation"]) == (50000, 36000, 18000)
    assert report["net_profit"] == -4000


def test_return_limit_and_order_locked(s, admin, product):
    oid = sell(s, admin, product)
    item = s.sales.items(oid)[0]["id"]
    with pytest.raises(AppError):
        s.returns.save_return(admin, oid, [ReturnLine(item, 3, "sellable")], "x")
    s.returns.save_return(admin, oid, [ReturnLine(item, 2, "sellable")], "x")
    with pytest.raises(AppError):
        s.sales.cancel_order(admin, oid)


def test_edit_return(s, admin, product):
    oid = sell(s, admin, product, qty=3)
    item = s.sales.items(oid)[0]["id"]
    rid = s.returns.save_return(admin, oid, [ReturnLine(item, 2, "sellable")], "x")
    s.returns.save_return(admin, oid, [ReturnLine(item, 1, "damaged")], "y", return_id=rid)
    assert stock(s, product) == 7
    assert s.finance.balances()["cash"] == 50000
    assert len(s.depreciation.entries()) == 1


def test_return_offsets_debt_first(s, admin, product, customer):
    oid = sell(s, admin, product, payment="debt", customer_id=customer, paid=40000)
    item = s.sales.items(oid)[0]["id"]
    rid = s.returns.save_return(admin, oid, [ReturnLine(item, 1, "sellable")], "x")
    ret = s.returns.get(rid)
    assert (ret["debt_offset"], ret["cash_refund"]) == (10000, 15000)
    assert s.customers.debt(customer) == 0


def test_exchange_is_atomic(s, admin, product):
    other = s.catalog.save_product(admin, {"name": "Muối", "retail_price": 5000, "stock": 1})
    oid = sell(s, admin, product)
    item = s.sales.items(oid)[0]["id"]
    with pytest.raises(AppError):
        s.returns.save_return(admin, oid, [ReturnLine(item, 1, "sellable")], "đổi",
                              exchange_lines=[CartLine(other, 5, 5000)])
    assert stock(s, product) == 8 and s.returns.search() == []
    s.returns.save_return(admin, oid, [ReturnLine(item, 1, "sellable")], "đổi",
                          exchange_lines=[CartLine(other, 1, 5000)])
    assert stock(s, product) == 9 and stock(s, other) == 0
    assert s.finance.balances()["cash"] == 50000 - 25000 + 5000


def test_tax_excluded_from_revenue(s, admin, product):
    s.settings.save(admin, {"tax_rate": "10"})
    oid = sell(s, admin, product)
    assert s.sales.get(oid)["total"] == 55000
    assert s.reports.summary(TODAY, TODAY)["revenue"] == 50000


def test_write_off_and_asset_depreciation(s, admin, product):
    s.depreciation.write_off(admin, product, 1, "expired", "hết hạn")
    assert stock(s, product) == 9
    month = TODAY[:7]
    s.depreciation.add_asset(admin, "Tủ mát", 12_000_000, 0, 12, f"{month}-01")
    assert s.depreciation.post_month(admin, month) == 1
    assert s.depreciation.post_month(admin, month) == 0
    assert sum(d["amount"] for d in s.depreciation.entries("asset")) == 1_000_000
    for args in (("X", 100, 100, 1), ("X", 100, 0, 0)):
        with pytest.raises(AppError):
            s.depreciation.add_asset(admin, *args, TODAY)


def test_vouchers_and_shift(s, admin):
    s.finance.add_voucher(admin, "capital", 1_000_000, "cash", "đầu kỳ")
    vid = s.finance.add_voucher(admin, "expense", 200_000, "cash", "tiền điện")
    assert s.finance.close_shift(admin, 790_000) == -10_000
    assert s.finance.shift_summary() == {"opening": 790_000, "moved": 0, "expected": 790_000}
    assert s.finance.balances()["cash"] == 790_000
    assert s.reports.summary(TODAY, TODAY)["expense"] == 210_000
    s.finance.reverse_voucher(admin, vid)
    assert s.finance.balances()["cash"] == 990_000
    with pytest.raises(AppError):
        s.finance.reverse_voucher(admin, vid)


def test_report_groups_and_empty_period(s, admin, product):
    sell(s, admin, product)
    for by in ("day", "month", "category", "staff"):
        assert s.reports.grouped(by, TODAY, TODAY)[0]["value"] == 50000
    empty = s.reports.summary("2000-01-01", "2000-01-01")
    assert empty["revenue"] == 0 and empty["margin"] == 0  # không chia cho 0
    with pytest.raises(AppError):
        s.reports.summary(TODAY, "2000-01-01")


def test_exchange_order_can_still_be_edited(s, admin, product):
    other = s.catalog.save_product(admin, {"name": "Muối", "retail_price": 5000, "stock": 5})
    oid = sell(s, admin, product)
    item = s.sales.items(oid)[0]["id"]
    rid = s.returns.save_return(admin, oid, [ReturnLine(item, 1, "sellable")], "đổi",
                                exchange_lines=[CartLine(other, 1, 5000)])
    new_id = s.returns.get(rid)["exchange_order_id"]
    s.sales.save_order(admin, [CartLine(other, 2, 5000)], order_id=new_id)
    assert stock(s, other) == 3


def test_cancel_write_off_and_category_crud(s, admin, product):
    did = s.depreciation.write_off(admin, product, 2, "damaged", "vỡ")
    s.depreciation.cancel_entry(admin, did)
    assert stock(s, product) == 10 and s.depreciation.entries() == []
    cid = s.catalog.add_category(admin, "Tạm")
    s.catalog.rename_category(admin, cid, "Mới")
    assert s.catalog.categories()[0]["path"] == "Mới"
    s.catalog.delete_category(admin, cid)
    assert s.catalog.categories() == []


def test_supplier_and_group_filter(s, admin):
    ids = [s.catalog.save_product(admin, dict(name=name, retail_price=1000,
                                              category_id=s.catalog.ensure_category_path(admin, path)))
           for name, path in [("A", "NCC1"), ("B", "NCC1 > Tủ"), ("C", "NCC1 > Tủ > Tủ nhỏ"), ("D", "NCC2 > Tủ")]]
    one, two = (c["id"] for c in s.catalog.suppliers())
    assert [g["label"] for g in s.catalog.groups(one)] == ["Tủ", "Tủ > Tủ nhỏ"]
    assert [g["label"] for g in s.catalog.groups(two)] == ["Tủ"]
    assert len(s.catalog.groups()) == 3 and s.catalog.groups(999) == []
    found = lambda cid: [p["id"] for p in s.catalog.search("", cid)[0]]
    assert found(one) == ids[:3]
    assert found(s.catalog.groups(one)[0]["id"]) == ids[1:3]
