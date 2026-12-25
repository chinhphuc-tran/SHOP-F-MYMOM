"""Cấu hình chung. Mọi đường dẫn đều tính tương đối từ thư mục dữ liệu."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
# Khi đóng gói bằng `flet build`, Flet cấp thư mục ghi được qua FLET_APP_STORAGE_DATA.
DATA_DIR = Path(os.getenv("SHOP_DATA_DIR") or os.getenv("FLET_APP_STORAGE_DATA") or BASE_DIR / "data")
DB_PATH = DATA_DIR / "shop.db"
BACKUP_DIR = (BASE_DIR / "backups") if DATA_DIR == BASE_DIR / "data" else DATA_DIR / "backups"
EXPORT_DIR = DATA_DIR / "exports"
FONT_DIR = BASE_DIR / "assets" / "fonts"

PAGE_SIZE = 50
DRAFT_DEBOUNCE_SECONDS = 0.6
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
API_CACHE_TTL_SECONDS = 6 * 3600
RATE_API_URL = "https://open.er-api.com/v6/latest/USD"

DEFAULT_SETTINGS = {
    "shop_name": "Cửa hàng của tôi",
    "shop_address": "",
    "shop_phone": "",
    "tax_rate": "0",
    "allow_register": "1",
    "printer_host": "",
    "printer_port": "9100",
    "bank_bin": "",
    "bank_account": "",
    "bank_holder": "",
}


def ensure_dirs() -> None:
    for folder in (DATA_DIR, BACKUP_DIR, EXPORT_DIR):
        folder.mkdir(parents=True, exist_ok=True)
