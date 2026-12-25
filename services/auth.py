"""Tài khoản và cấu hình."""
import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import datetime, timedelta

from config import DEFAULT_SETTINGS
from models import User, make_user
from repositories import now

from . import validators as v
from .base import BaseService
from .vietqr import BANKS, ascii_text

ITERATIONS = 200_000


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()


class SettingsService(BaseService):
    def get(self, key: str) -> str:
        value = self.db.scalar("SELECT value FROM app_settings WHERE key=?", (key,))
        return DEFAULT_SETTINGS.get(key, "") if value is None else value

    def save(self, actor: User, values: dict) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            clean, old = {}, {}
            for key, value in values.items():
                if key not in DEFAULT_SETTINGS:
                    raise v.AppError(f"Cấu hình không hỗ trợ: {key}")
                value = str(value or "").strip()
                if key == "shop_name":
                    value = v.required(value, "Tên cửa hàng", 80)
                elif key == "tax_rate":
                    value = str(v.percent(value or 0, "Thuế suất"))
                elif key == "shop_phone":
                    value = v.phone(value)
                elif key == "printer_port":
                    value = str(v.integer(value, "Cổng máy in", 1, 65535))
                elif key == "allow_register":
                    value = "1" if value == "1" else "0"
                    if value != self.get(key):
                        self.require(actor, "manage_registration")
                elif key == "bank_account":
                    value = value.replace(" ", "")
                    if value and not re.fullmatch(r"[A-Za-z0-9]{6,19}", value):
                        raise v.AppError("Số tài khoản gồm 6-19 chữ số hoặc chữ, không dấu.")
                elif key == "bank_bin":
                    if value and value not in BANKS:
                        raise v.AppError("Ngân hàng không hợp lệ.")
                elif key == "bank_holder":
                    value = ascii_text(value, 50)
                if key.startswith("bank_") and value != self.get(key):
                    self.require(actor, "manage_bank")
                old[key], clean[key] = self.get(key), value
            self._check_bank(actor, clean)
            for key, value in clean.items():
                self.db.execute(
                    "INSERT INTO app_settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
            self.audit(actor, "update", "app_settings", None, old, clean)


    def _check_bank(self, actor, clean: dict) -> None:
        keys = ("bank_bin", "bank_account", "bank_holder")
        if not any(k in clean for k in keys):
            return
        values = [clean.get(k, self.get(k)) for k in keys]
        if any(values) and not all(values):
            raise v.AppError("Nhập đủ ngân hàng, số tài khoản và tên chủ tài khoản (hoặc để trống cả ba).")


class AuthService(BaseService):
    def has_users(self) -> bool:
        return bool(self.db.scalar("SELECT COUNT(*) FROM users"))

    def register(self, username: str, full_name: str, password: str, confirm: str) -> User:
        username, full_name = v.username(username), v.required(full_name, "Họ tên", 80)
        v.password(password)
        if password != confirm:
            raise v.AppError("Mật khẩu nhập lại không khớp.")
        try:
            with self.db.transaction():
                first = not self.has_users()
                if not first and SettingsService(self.db).get("allow_register") != "1":
                    raise v.AppError("Quản trị viên đã tắt chức năng đăng ký.")
                salt = secrets.token_hex(16)
                uid = self.repo.users.insert(
                    username=username, full_name=full_name, salt=salt,
                    password_hash=hash_password(password, salt),
                    role="admin" if first else "staff", created_at=now())
                user = make_user(self.repo.users.get(uid))
                self.audit(user, "register", "users", uid, new=self.repo.users.get(uid))
                return user
        except sqlite3.IntegrityError:
            raise v.AppError("Tên đăng nhập đã tồn tại.") from None

    def login(self, username: str, password: str) -> User:
        # Lưu số lần sai trong transaction riêng, báo lỗi SAU khi đã commit.
        error = None
        with self.db.transaction():
            row = self.db.one("SELECT * FROM users WHERE username=? AND active=1", (str(username or "").strip(),))
            if not row:
                error = "Sai tên đăng nhập hoặc mật khẩu."
            elif row["locked_until"] and row["locked_until"] > now():
                error = f"Tài khoản tạm khóa đến {row['locked_until']}."
            elif not hmac.compare_digest(row["password_hash"], hash_password(str(password or ""), row["salt"])):
                fails = row["failed_count"] + 1
                lock = None
                if fails >= 5:
                    lock = (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
                    fails = 0
                self.repo.users.update(row["id"], failed_count=fails, locked_until=lock)
                error = "Sai tên đăng nhập hoặc mật khẩu."
            else:
                self.repo.users.update(row["id"], failed_count=0, locked_until=None)
                user = make_user(row)
                self.audit(user, "login", "users", row["id"])
        if error:
            raise v.AppError(error)
        return user

    def logout(self, actor: User) -> None:
        with self.db.transaction():
            self.audit(actor, "logout", "users", actor.id)

    def change_password(self, actor: User, old: str, new: str, confirm: str) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            row = self.repo.users.get(actor.id)
            if not hmac.compare_digest(row["password_hash"], hash_password(str(old or ""), row["salt"])):
                raise v.AppError("Mật khẩu hiện tại không đúng.")
            v.password(new)
            if new != confirm:
                raise v.AppError("Mật khẩu nhập lại không khớp.")
            salt = secrets.token_hex(16)
            self.repo.users.update(actor.id, salt=salt, password_hash=hash_password(new, salt))
            self.audit(actor, "change_password", "users", actor.id)

    def list_users(self, actor: User) -> list[dict]:
        self.require(actor)
        return self.db.query("SELECT id,username,full_name,role,created_at FROM users WHERE active=1 ORDER BY id")

    def delete_user(self, actor: User, user_id: int) -> None:
        """Xóa mềm: giữ lại lịch sử đơn/audit, giải phóng tên đăng nhập."""
        with self.db.transaction():
            actor = self.require(actor, "delete_user")
            row = self.found(self.repo.users, user_id, "tài khoản")
            if not row["active"] or row["role"] != "staff":
                raise v.AppError("Chỉ xóa được tài khoản nhân viên đang hoạt động.")
            self.repo.users.update(user_id, active=0, username=f"{row['username']}#deleted{user_id}",
                                   password_hash="", salt="00")
            self.db.execute("DELETE FROM drafts WHERE user_id=?", (user_id,))
            self.audit(actor, "delete", "users", user_id, old=row)

    def audit_entries(self, actor: User, search: str = "", limit: int = 200, offset: int = 0) -> list[dict]:
        self.require(actor, "view_audit")
        like = f"%{search.strip()}%"
        return self.db.query(
            "SELECT * FROM audit_log WHERE username LIKE ? OR action LIKE ? OR entity LIKE ? "
            "ORDER BY id DESC LIMIT ? OFFSET ?", (like, like, like, limit, offset))
