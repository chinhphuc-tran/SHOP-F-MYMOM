"""Sao lưu/khôi phục, import sổ giấy, chứng từ ảnh, bản nháp, dữ liệu mẫu."""
import csv
import io
import json
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from config import BACKUP_DIR, MAX_ATTACHMENT_BYTES
from models import CartLine, User
from repositories import now

from . import validators as v
from .base import BaseService
from .catalog import CatalogService
from .customers import CustomerService

# Xóa theo thứ tự con trước, cha sau.
BUSINESS_TABLES = ["drafts", "depreciation", "return_items", "returns", "order_items", "orders",
                   "stock_ledger", "cash_ledger", "debt_ledger", "shifts", "assets", "products",
                   "categories", "customers", "attachments", "api_cache"]

PRODUCT_COLUMNS = ["code", "name", "category", "unit", "cost_price", "retail_price",
                   "wholesale_price", "stock", "min_stock"]
CUSTOMER_COLUMNS = ["name", "phone", "address", "email", "opening_debt"]


class BackupService(BaseService):
    def __init__(self, db, folder: Path = BACKUP_DIR):
        super().__init__(db)
        self.folder = Path(folder)

    def backup(self, actor: User, label: str = "backup") -> str:
        actor = self.require(actor)
        self.folder.mkdir(parents=True, exist_ok=True)
        name = f"{label}_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        self.db.backup_to(self.folder / name)
        with self.db.transaction():
            self.audit(actor, "backup", "database", name)
        return name

    def list(self) -> list[str]:
        return sorted((p.name for p in self.folder.glob("*.db")), reverse=True)

    def restore(self, actor: User, name: str) -> None:
        actor = self.require(actor, "restore_data")
        path = self.folder / Path(name).name
        if not path.is_file():
            raise v.AppError("Không tìm thấy file sao lưu.")
        try:
            check = sqlite3.connect(path)
            try:
                ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            finally:
                check.close()
        except sqlite3.DatabaseError:
            ok, tables = False, set()
        if not ok or not {"users", "products", "orders", "audit_log"} <= tables:
            raise v.AppError("File sao lưu hỏng hoặc không đúng định dạng.")
        self.backup(actor, "truoc_khoi_phuc")
        self.db.restore_from(path)
        self.db.init_schema()
        with self.db.transaction():
            self.audit(actor, "restore", "database", path.name)

    def reset_sample(self, actor: User) -> None:
        """Xóa dữ liệu nghiệp vụ (giữ tài khoản, cấu hình, audit_log) rồi tạo dữ liệu mẫu."""
        actor = self.require(actor, "restore_data")
        self.backup(actor, "truoc_du_lieu_mau")
        with self.db.transaction():
            for table in BUSINESS_TABLES:
                if table == "categories":
                    self.db.execute("UPDATE categories SET parent_id=NULL")
                self.db.execute(f"DELETE FROM {table}")
            seed_sample(self.db, actor)
            self.audit(actor, "reset_sample", "database")


def seed_sample(db, actor: User) -> None:
    from .sales import SalesService
    catalog, customers, sales = CatalogService(db), CustomerService(db), SalesService(db)
    samples = [
        ("Đường cát trắng 1kg", "NCC Minh Phát > Gia vị", "gói", 18000, 24000, 22000, 80, 10),
        ("Nước mắm 500ml", "NCC Minh Phát > Gia vị", "chai", 28000, 36000, 33000, 40, 8),
        ("Gạo thơm 5kg", "NCC Minh Phát > Lương thực", "túi", 95000, 120000, 112000, 25, 5),
        ("Mì gói (thùng 30)", "NCC Minh Phát > Thực phẩm > Ăn liền", "thùng", 92000, 115000, 105000, 6, 8),
        ("Nước suối 500ml", "NCC Hải An > Đồ uống", "chai", 3000, 5000, 4200, 240, 48),
        ("Bột giặt 3kg", "NCC Hải An > Hóa mỹ phẩm", "túi", 98000, 129000, 119000, 0, 4),
    ]
    with db.transaction():
        ids = []
        for name, cat, unit, cost, retail, whole, stock, low in samples:
            ids.append(catalog.save_product(actor, dict(
                name=name, category_id=catalog.ensure_category_path(actor, cat), unit=unit, cost_price=cost,
                retail_price=retail, wholesale_price=whole, stock=stock, min_stock=low)))
        cid = customers.save(actor, dict(name="Tạp hóa Cô Ba", phone="0912345678",
                                         address="12 Chợ Lớn", opening_debt=350000))
        customers.save(actor, dict(name="Anh Tuấn", phone="0987654321"))
        sales.save_order(actor, [CartLine(ids[0], 2, 24000), CartLine(ids[4], 6, 5000)])
        sales.save_order(actor, [CartLine(ids[2], 3, 112000), CartLine(ids[1], 5, 33000)],
                         sale_type="wholesale", payment="debt", customer_id=cid, paid=100000)


class ImportService(BaseService):
    def template(self, kind: str) -> bytes:
        cols = PRODUCT_COLUMNS if kind == "products" else CUSTOMER_COLUMNS
        example = (["", "Sữa đặc 380g", "NCC Minh Phát > Sữa", "lon", 20000, 26000, 24000, 50, 5]
                   if kind == "products" else ["Chị Lan", "0901234567", "5 Lê Lợi", "", 150000])
        out = io.StringIO()
        csv.writer(out).writerows([cols, example])
        return out.getvalue().encode("utf-8-sig")

    def read_rows(self, filename: str, data: bytes) -> list[dict]:
        try:
            if filename.lower().endswith(".csv"):
                rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
            elif filename.lower().endswith(".xlsx"):
                from openpyxl import load_workbook
                sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
                rows = [list(r) for r in sheet.iter_rows(values_only=True)]
            else:
                raise v.AppError("Chỉ hỗ trợ file .csv hoặc .xlsx.")
        except UnicodeDecodeError:
            raise v.AppError("File CSV phải lưu dạng UTF-8.") from None
        except (OSError, KeyError, ValueError, csv.Error, zipfile.BadZipFile):
            raise v.AppError("Không đọc được file (hỏng hoặc sai định dạng).") from None
        if len(rows) < 2:
            raise v.AppError("File không có dữ liệu.")
        head = [str(h or "").strip().lower() for h in rows[0]]
        return [{h: ("" if c is None else c) for h, c in zip(head, r)}
                for r in rows[1:] if any(c not in (None, "") for c in r)]

    def import_file(self, actor: User, kind: str, filename: str, data: bytes) -> int:
        """Tất cả hoặc không: một dòng lỗi thì ROLLBACK toàn bộ."""
        rows = self.read_rows(filename, data)
        catalog, customers = CatalogService(self.db), CustomerService(self.db)
        need = "name"
        if not rows or need not in rows[0]:
            raise v.AppError("Thiếu cột 'name'. Hãy tải file mẫu.")
        with self.db.transaction():
            actor = self.require(actor)
            for number, row in enumerate(rows, start=2):
                try:
                    if kind == "products":
                        row["category_id"] = catalog.ensure_category_path(actor, row.get("category"))
                        for key in ("cost_price", "retail_price"):
                            row[key] = 0 if row.get(key) in (None, "") else row[key]
                        catalog.save_product(actor, row)
                    else:
                        phone = row.get("phone")
                        if isinstance(phone, (int, float)):  # Excel làm mất số 0 đầu
                            row["phone"] = "0" + str(int(phone))
                        customers.save(actor, row)
                except v.AppError as err:
                    raise v.AppError(f"Dòng {number}: {err}") from None
            self.audit(actor, "import", kind, filename, new={"rows": len(rows)})
        return len(rows)


class AttachmentService(BaseService):
    TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
             ".webp": "image/webp", ".pdf": "application/pdf"}

    def add(self, actor: User, filename: str, data: bytes, note: str = "",
            entity: str = "paper_ledger", entity_id=None) -> int:
        filename = Path(str(filename)).name
        mime = self.TYPES.get(Path(filename).suffix.lower())
        if not mime:
            raise v.AppError("Chỉ nhận ảnh JPG, PNG, WEBP hoặc PDF.")
        if not data or len(data) > MAX_ATTACHMENT_BYTES:
            raise v.AppError("File rỗng hoặc lớn hơn 5 MB.")
        with self.db.transaction():
            actor = self.require(actor)
            aid = self.repo.attachments.insert(
                entity=entity, entity_id=None if entity_id is None else str(entity_id), filename=filename,
                mime=mime, data=data, note=str(note or "")[:300], user_id=actor.id, created_at=now())
            self.audit(actor, "create", "attachments", aid, new={"filename": filename, "bytes": len(data)})
        return aid

    def list(self, search: str = "") -> list[dict]:
        like = f"%{search.strip()}%"
        return self.db.query(
            "SELECT id,entity,entity_id,filename,mime,note,created_at,LENGTH(data) AS size FROM attachments "
            "WHERE filename LIKE ? OR note LIKE ? ORDER BY id DESC LIMIT 100", (like, like))

    def get(self, attachment_id: int) -> dict:
        return self.found(self.repo.attachments, attachment_id, "chứng từ")

    def delete(self, actor: User, attachment_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            old = self.get(attachment_id)
            self.repo.attachments.delete(attachment_id)
            self.audit(actor, "delete", "attachments", attachment_id, old=old)


class DraftService(BaseService):
    """Bản nháp theo từng người dùng (không ghi audit vì lưu liên tục)."""

    def save(self, actor: User, kind: str, payload: dict) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            self.db.execute(
                "INSERT INTO drafts(user_id,kind,payload,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id,kind) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                (actor.id, kind, json.dumps(payload, ensure_ascii=False), now()))

    def load(self, actor: User, kind: str) -> dict | None:
        row = self.db.one("SELECT payload FROM drafts WHERE user_id=? AND kind=?", (actor.id, kind))
        try:
            return json.loads(row["payload"]) if row else None
        except json.JSONDecodeError:
            return None

    def clear(self, actor: User, kind: str) -> None:
        self.db.execute("DELETE FROM drafts WHERE user_id=? AND kind=?", (actor.id, kind))
