import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repositories import SqliteDatabase  # noqa: E402
from services import Services  # noqa: E402


@pytest.fixture
def s(tmp_path):
    db = SqliteDatabase(tmp_path / "test.db")
    services = Services(db)
    services.backup.folder = tmp_path / "backups"
    yield services
    db.close()


@pytest.fixture
def admin(s):
    return s.auth.register("chu", "Chủ tiệm", "matkhau123", "matkhau123")


@pytest.fixture
def staff(s, admin):
    return s.auth.register("nhanvien", "Nhân Viên", "matkhau123", "matkhau123")


@pytest.fixture
def product(s, admin):
    return s.catalog.save_product(admin, {"name": "Đường cát", "cost_price": 18000,
                                          "retail_price": 25000, "stock": 10, "min_stock": 3})


@pytest.fixture
def customer(s, admin):
    return s.customers.save(admin, {"name": "Cô Ba", "phone": "0912345678"})
