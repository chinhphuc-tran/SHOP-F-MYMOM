"""Tài khoản, phân quyền, validate, toàn vẹn CSDL."""
import sqlite3

import pytest

from services import AppError, PermissionDenied, validators as v


def test_pragmas(s):
    assert s.db.scalar("PRAGMA foreign_keys") == 1
    assert s.db.scalar("PRAGMA journal_mode") == "wal"
    assert s.db.scalar("PRAGMA busy_timeout") == 5000


def test_first_user_is_admin_then_staff(admin, staff):
    assert (admin.role, staff.role) == ("admin", "staff")


def test_password_is_hashed(s, admin):
    row = s.db.one("SELECT * FROM users")
    assert "matkhau123" not in (row["password_hash"], row["salt"])


@pytest.mark.parametrize("name,password,confirm", [
    ("ab", "matkhau123", "matkhau123"), ("hople", "ngan1", "ngan1"),
    ("hople", "chicochu", "chicochu"), ("hople", "matkhau123", "khac12345")])
def test_register_invalid(s, admin, name, password, confirm):
    with pytest.raises(AppError):
        s.auth.register(name, "Tên", password, confirm)


def test_duplicate_username_is_case_insensitive(s, admin):
    with pytest.raises(AppError, match="đã tồn tại"):
        s.auth.register("CHU", "Khác", "matkhau123", "matkhau123")


def test_login_and_lockout(s, admin):
    assert s.auth.login("chu", "matkhau123").id == admin.id
    for _ in range(5):
        with pytest.raises(AppError):
            s.auth.login("chu", "sai-mat-khau")
    with pytest.raises(AppError, match="tạm khóa"):
        s.auth.login("chu", "matkhau123")


def test_change_password(s, admin):
    with pytest.raises(AppError):
        s.auth.change_password(admin, "sai", "moimoi123", "moimoi123")
    s.auth.change_password(admin, "matkhau123", "moimoi123", "moimoi123")
    assert s.auth.login("chu", "moimoi123")


def test_staff_admin_only_actions(s, admin, staff):
    with pytest.raises(PermissionDenied):
        s.auth.delete_user(staff, admin.id)
    with pytest.raises(PermissionDenied):
        s.auth.audit_entries(staff)
    name = s.backup.backup(staff)
    with pytest.raises(PermissionDenied):
        s.backup.restore(staff, name)
    with pytest.raises(PermissionDenied):
        s.backup.reset_sample(staff)
    with pytest.raises(PermissionDenied):
        s.settings.save(staff, {"allow_register": "0"})
    assert s.auth.audit_entries(admin)


def test_deleted_staff_loses_access(s, admin, staff):
    s.auth.delete_user(admin, staff.id)
    with pytest.raises(PermissionDenied):
        s.catalog.add_category(staff, "X")
    with pytest.raises(AppError):
        s.auth.login("nhanvien", "matkhau123")
    assert s.auth.register("nhanvien", "Người mới", "matkhau123", "matkhau123")


def test_cannot_delete_admin(s, admin):
    with pytest.raises(AppError):
        s.auth.delete_user(admin, admin.id)


def test_rollback_on_error(s, admin):
    with pytest.raises(sqlite3.IntegrityError):
        with s.db.transaction():
            s.catalog.add_category(admin, "Tạm")
            s.db.execute("INSERT INTO products(code) VALUES('X')")
    assert s.catalog.categories() == []


def test_foreign_key_enforced(s):
    with pytest.raises(sqlite3.IntegrityError):
        s.db.execute("INSERT INTO order_items(order_id,product_id,qty,price,cost) VALUES(99,99,1,1,1)")


@pytest.mark.parametrize("raw,expected", [("0", 0), ("1.000.000", 1000000), ("1,500", 1500), (25.0, 25)])
def test_integer_valid(raw, expected):
    assert v.integer(raw, "Số") == expected


@pytest.mark.parametrize("raw", ["", "abc", "12.5", "-1", None, 1.5, "1.00", 10**13])
def test_integer_invalid(raw):
    with pytest.raises(AppError):
        v.integer(raw, "Số")


@pytest.mark.parametrize("func,good,bad", [
    (v.phone, "+84912345678", "12345"), (v.email, "a@b.vn", "a@b"), (v.code, "sp-01", "mã có dấu"),
    (v.iso_date, "2028-02-29", "2027-02-29"), (v.iso_date, "2026-12-31", "31/12/2026")])
def test_regex_validators(func, good, bad):
    assert func(good)
    with pytest.raises(AppError):
        func(bad)


def test_settings(s, admin):
    s.settings.save(admin, {"tax_rate": "1,5", "shop_name": "Tiệm A"})
    assert s.settings.get("tax_rate") == "1.5"
    for bad in ({"tax_rate": "101"}, {"shop_name": ""}, {"printer_port": "70000"}):
        with pytest.raises(AppError):
            s.settings.save(admin, bad)
