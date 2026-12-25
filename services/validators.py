"""Kiểm tra dữ liệu đầu vào."""
import re
import unicodedata
from datetime import date


class AppError(Exception):
    """Lỗi nghiệp vụ, thông báo hiển thị trực tiếp cho người dùng."""


class PermissionDenied(AppError):
    pass


PHONE_RE = re.compile(r"^(0|\+84)\d{9,10}$")
EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,19}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONEY_RE = re.compile(r"^(\d+|\d{1,3}(\.\d{3})+|\d{1,3}(,\d{3})+)$")
MAX_NUMBER = 10**12


def required(value, label: str, max_len: int = 200) -> str:
    text = str(value or "").strip()
    if not text:
        raise AppError(f"{label} không được để trống.")
    if len(text) > max_len:
        raise AppError(f"{label} tối đa {max_len} ký tự.")
    return text


def integer(value, label: str, minimum: int = 0, maximum: int = MAX_NUMBER) -> int:
    """Nhận 1000000, '1.000.000' hoặc '1,000,000'. Từ chối số lẻ như '12.5'."""
    if isinstance(value, bool) or value is None:
        raise AppError(f"{label} không hợp lệ.")
    if isinstance(value, float):
        if not value.is_integer():
            raise AppError(f"{label} phải là số nguyên.")
        number = int(value)
    elif isinstance(value, int):
        number = value
    else:
        text = str(value).strip().replace(" ", "")
        sign = -1 if text.startswith("-") else 1
        body = text.lstrip("-")
        if not MONEY_RE.match(body):
            raise AppError(f"{label} phải là số nguyên hợp lệ.")
        number = sign * int(body.replace(".", "").replace(",", ""))
    if number < minimum:
        raise AppError(f"{label} phải ≥ {minimum:,}.".replace(",", "."))
    if number > maximum:
        raise AppError(f"{label} quá lớn (tối đa {maximum:,}).".replace(",", "."))
    return number


def percent(value, label: str) -> float:
    try:
        number = float(str(value).strip().replace(",", "."))
    except ValueError:
        raise AppError(f"{label} phải là số.") from None
    if not 0 <= number <= 100:
        raise AppError(f"{label} phải từ 0 đến 100.")
    return number


def phone(value, needed: bool = False) -> str:
    text = re.sub(r"[\s.-]", "", str(value or ""))
    if not text and not needed:
        return ""
    if not PHONE_RE.match(text):
        raise AppError("Số điện thoại không hợp lệ (ví dụ 0912345678 hoặc +84912345678).")
    return text


def email(value) -> str:
    text = str(value or "").strip()
    if text and not EMAIL_RE.match(text):
        raise AppError("Email không hợp lệ.")
    return text


def code(value) -> str:
    text = str(value or "").strip().upper()
    if not CODE_RE.match(text):
        raise AppError("Mã gồm 2-20 ký tự A-Z, 0-9, '-' hoặc '_'.")
    return text


def iso_date(value, label: str = "Ngày") -> str:
    text = str(value or "").strip()
    if not DATE_RE.match(text):
        raise AppError(f"{label} phải có dạng YYYY-MM-DD.")
    try:
        date.fromisoformat(text)
    except ValueError:
        raise AppError(f"{label} không tồn tại: {text}.") from None
    return text


def username(value) -> str:
    text = str(value or "").strip()
    if not USERNAME_RE.match(text):
        raise AppError("Tên đăng nhập gồm 3-30 ký tự chữ, số, '.' hoặc '_'.")
    return text


def password(value) -> str:
    text = str(value or "")
    if len(text) < 8 or not re.search(r"[A-Za-z]", text) or not re.search(r"\d", text):
        raise AppError("Mật khẩu cần ít nhất 8 ký tự, gồm cả chữ và số.")
    return text


def fold(text: str) -> str:
    """Bỏ dấu + chữ thường để tìm kiếm tiếng Việt ('duong' khớp 'Đường')."""
    text = str(text or "").lower().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def vnd(amount) -> str:
    return f"{int(amount or 0):,}".replace(",", ".") + " đ"
