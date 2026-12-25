"""Nhóm hàng, sản phẩm, kho."""
import sqlite3

from models import User
from repositories import now

from . import validators as v
from .base import BaseService


class CatalogService(BaseService):
    # ----- Nhóm hàng đa cấp -----
    def categories(self) -> list[dict]:
        """Danh sách cây, có trường 'path' dạng 'Cha > Con'."""
        return self.db.query(
            "WITH RECURSIVE t(id,parent_id,path) AS ("
            " SELECT id,parent_id,name FROM categories WHERE parent_id IS NULL"
            " UNION ALL SELECT c.id,c.parent_id,t.path||' > '||c.name FROM categories c JOIN t ON c.parent_id=t.id)"
            " SELECT * FROM t ORDER BY path")

    def suppliers(self) -> list[dict]:
        """Nhà cung cấp là cấp gốc của cây nhóm."""
        return [c for c in self.categories() if c["parent_id"] is None]

    def groups(self, supplier_id: int | None = None) -> list[dict]:
        """Nhóm và nhóm con. Chọn nhà cung cấp thì 'label' là đường dẫn bên trong nhà cung cấp đó."""
        rows = self.categories()
        if not supplier_id:
            return [{**c, "label": c["path"]} for c in rows if c["parent_id"] is not None]
        root = next((c for c in rows if c["id"] == supplier_id and c["parent_id"] is None), None)
        prefix = f"{root['path']} > " if root else None
        return [{**c, "label": c["path"][len(prefix):]} for c in rows if prefix and c["path"].startswith(prefix)]

    def add_category(self, actor: User, name: str, parent_id: int | None = None) -> int:
        name = v.required(name, "Tên nhóm", 60)
        if ">" in name:
            raise v.AppError("Tên nhóm không được chứa ký tự '>'.")
        try:
            with self.db.transaction():
                actor = self.require(actor)
                cid = self.repo.categories.insert(name=name, parent_id=parent_id)
                self.audit(actor, "create", "categories", cid, new={"name": name, "parent_id": parent_id})
                return cid
        except sqlite3.IntegrityError:
            raise v.AppError("Nhóm hàng đã tồn tại hoặc nhóm cha không hợp lệ.") from None

    def ensure_category_path(self, actor: User, path: str) -> int | None:
        parent = None
        for name in [p.strip() for p in str(path or "").split(">") if p.strip()]:
            row = self.db.one("SELECT id FROM categories WHERE IFNULL(parent_id,0)=? AND name=?", (parent or 0, name))
            parent = row["id"] if row else self.add_category(actor, name, parent)
        return parent

    def rename_category(self, actor: User, category_id: int, name: str) -> None:
        name = v.required(name, "Tên nhóm", 60)
        if ">" in name:
            raise v.AppError("Tên nhóm không được chứa ký tự '>'.")
        try:
            with self.db.transaction():
                actor = self.require(actor)
                old = self.found(self.repo.categories, category_id, "nhóm hàng")
                self.repo.categories.update(category_id, name=name)
                self.audit(actor, "update", "categories", category_id, old, {**old, "name": name})
        except sqlite3.IntegrityError:
            raise v.AppError("Tên nhóm đã tồn tại cùng cấp.") from None

    def delete_category(self, actor: User, category_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.categories, category_id, "nhóm hàng")
            if self.db.one("SELECT 1 AS x FROM categories WHERE parent_id=?", (category_id,)) or self.db.one(
                    "SELECT 1 AS x FROM products WHERE category_id=? AND active=1", (category_id,)):
                raise v.AppError("Nhóm còn nhóm con hoặc còn sản phẩm.")
            self.db.execute("UPDATE products SET category_id=NULL WHERE category_id=?", (category_id,))
            self.repo.categories.delete(category_id)
            self.audit(actor, "delete", "categories", category_id, old=old)

    # ----- Sản phẩm -----
    def save_product(self, actor: User, data: dict, product_id: int | None = None) -> int:
        """Thêm (tự sinh mã nếu bỏ trống) hoặc sửa. Tồn kho chỉ đổi qua sổ kho."""
        clean = {
            "name": v.required(data.get("name"), "Tên sản phẩm", 150),
            "unit": v.required(data.get("unit") or "cái", "Đơn vị tính", 20),
            "category_id": int(data["category_id"]) if data.get("category_id") else None,
            "cost_price": v.integer(data.get("cost_price", 0), "Giá vốn"),
            "retail_price": v.integer(data.get("retail_price", 0), "Giá bán lẻ"),
            "wholesale_price": v.integer(data.get("wholesale_price") or data.get("retail_price", 0), "Giá bán sỉ"),
            "min_stock": v.integer(data.get("min_stock") or 0, "Tồn tối thiểu"),
        }
        opening = v.integer(data.get("stock") or 0, "Tồn đầu kỳ") if product_id is None else 0
        raw_code = str(data.get("code") or "").strip()
        try:
            with self.db.transaction():
                actor = self.require(actor)
                old = self.found(self.repo.products, product_id, "sản phẩm") if product_id else None
                if raw_code:
                    clean["code"] = v.code(raw_code)
                else:
                    clean["code"] = old["code"] if old else self.repo.products.next_code("SP")
                clean["search_text"] = v.fold(f"{clean['code']} {clean['name']}")
                if old:
                    self.repo.products.update(product_id, **clean)
                else:
                    product_id = self.repo.products.insert(**clean, created_at=now())
                    if opening:
                        self.move_stock(actor, product_id, opening, "opening", product_id, "Tồn đầu kỳ")
                self.audit(actor, "update" if old else "create", "products", product_id,
                           old, self.repo.products.get(product_id))
                return product_id
        except sqlite3.IntegrityError as err:
            if "code" in str(err):
                raise v.AppError("Mã sản phẩm đã tồn tại.") from None
            raise v.AppError("Dữ liệu sản phẩm vi phạm ràng buộc (kiểm tra nhóm hàng).") from None

    def delete_product(self, actor: User, product_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.products, product_id, "sản phẩm")
            if old["stock"]:
                raise v.AppError("Còn tồn kho. Hãy kiểm kê về 0 hoặc khấu hao trước khi xóa.")
            self.repo.products.update(product_id, active=0)
            self.audit(actor, "delete", "products", product_id, old=old)

    def search(self, text: str = "", category_id: int | None = None, state: str = "all",
               limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        where, params = ["p.active=1"], []
        for word in v.fold(text).split():
            where.append("p.search_text LIKE ?")
            params.append(f"%{word}%")
        if category_id:
            where.append("p.category_id IN (WITH RECURSIVE s(id) AS (SELECT ? UNION ALL "
                         "SELECT c.id FROM categories c JOIN s ON c.parent_id=s.id) SELECT id FROM s)")
            params.append(int(category_id))
        states = {"out": "p.stock=0", "low": "p.stock>0 AND p.stock<=p.min_stock", "ok": "p.stock>p.min_stock"}
        if state in states:
            where.append(states[state])
        cond = " AND ".join(where)
        total = self.db.scalar(f"SELECT COUNT(*) FROM products p WHERE {cond}", params)
        rows = self.db.query(
            f"SELECT p.*, c.name AS category FROM products p LEFT JOIN categories c ON c.id=p.category_id "
            f"WHERE {cond} ORDER BY p.name LIMIT ? OFFSET ?", (*params, limit, offset))
        return rows, total

    def low_stock_count(self) -> int:
        return self.db.scalar("SELECT COUNT(*) FROM products WHERE active=1 AND stock<=min_stock")

    # ----- Kho -----
    def move_stock(self, actor: User, product_id: int, qty: int, ref_type: str, ref_id,
                   note: str = "", unit_cost: int | None = None) -> None:
        """Điểm duy nhất làm thay đổi tồn kho; gọi bên trong transaction."""
        product = self.found(self.repo.products, product_id, "sản phẩm")
        balance = product["stock"] + qty
        if balance < 0:
            raise v.AppError(f"'{product['name']}' chỉ còn {product['stock']} {product['unit']}.")
        self.repo.products.update(product_id, stock=balance)
        self.repo.stock.post(amount=qty, ref_type=ref_type, ref_id=ref_id, user_id=actor.id, note=note,
                             product_id=product_id, balance_after=balance,
                             unit_cost=product["cost_price"] if unit_cost is None else unit_cost)

    def receive(self, actor: User, product_id: int, qty, unit_cost, method: str = "cash", note: str = "") -> None:
        """Nhập hàng: tăng tồn, tính giá vốn bình quân, ghi phiếu chi (method='none' nếu không chi)."""
        qty = v.integer(qty, "Số lượng nhập", 1, 10**7)
        unit_cost = v.integer(unit_cost, "Giá nhập")
        if method not in ("cash", "bank", "none"):
            raise v.AppError("Phương thức chi không hợp lệ.")
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.products, product_id, "sản phẩm")
            average = round((old["stock"] * old["cost_price"] + qty * unit_cost) / (old["stock"] + qty))
            self.move_stock(actor, product_id, qty, "purchase", product_id, note, unit_cost)
            self.repo.products.update(product_id, cost_price=average)
            if method != "none" and unit_cost:
                self.repo.cash.post(amount=-qty * unit_cost, method=method, category="purchase",
                                    ref_type="product", ref_id=product_id, user_id=actor.id,
                                    note=f"Nhập {qty} x {old['name']}")
            self.audit(actor, "receive", "products", product_id, old, self.repo.products.get(product_id))

    def stocktake(self, actor: User, product_id: int, counted, note: str = "") -> int:
        """Kiểm kê. Thiếu hàng được ghi vào khấu hao (hao hụt) để tính vào chi phí."""
        counted = v.integer(counted, "Số lượng thực tế", 0, 10**7)
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.products, product_id, "sản phẩm")
            diff = counted - old["stock"]
            if diff:
                self.move_stock(actor, product_id, diff, "stocktake", product_id, note)
            if diff < 0:
                self.repo.depreciation.insert(
                    kind="shrinkage", product_id=product_id, qty=-diff, amount=-diff * old["cost_price"],
                    note=note or "Thiếu khi kiểm kê", user_id=actor.id, at=now())
            self.audit(actor, "stocktake", "products", product_id, {"stock": old["stock"]}, {"stock": counted})
            return diff

    def stock_history(self, product_id: int) -> list[dict]:
        return self.db.query(
            "SELECT s.*, u.full_name AS user FROM stock_ledger s JOIN users u ON u.id=s.user_id "
            "WHERE product_id=? ORDER BY s.id DESC LIMIT 100", (product_id,))
