"""Thu chi, chốt ca, khấu hao hàng hóa và tài sản."""
import sqlite3
from datetime import date

from models import User
from repositories import now

from . import validators as v
from .base import BaseService
from .catalog import CatalogService

VOUCHER = {"expense": "Chi phí hoạt động", "income": "Thu khác", "capital": "Góp vốn / số dư đầu kỳ",
           "withdraw": "Chủ rút vốn"}
SIGN = {"expense": -1, "income": 1, "capital": 1, "withdraw": -1}
CASH_LABEL = {**VOUCHER, "sale": "Bán hàng", "debt_payment": "Thu nợ", "refund": "Hoàn tiền",
              "purchase": "Nhập hàng", "shift_diff": "Lệch quỹ khi chốt ca"}
DEP_KIND = {"damaged": "Hàng hư hỏng", "expired": "Hàng hết hạn", "shrinkage": "Hao hụt kiểm kê",
            "asset": "Tài sản / thiết bị"}


class FinanceService(BaseService):
    def add_voucher(self, actor: User, kind: str, amount, method: str, note: str) -> int:
        if kind not in VOUCHER or method not in ("cash", "bank"):
            raise v.AppError("Loại phiếu hoặc phương thức không hợp lệ.")
        amount = v.integer(amount, "Số tiền", 1)
        note = v.required(note, "Nội dung", 300)
        with self.db.transaction():
            actor = self.require(actor)
            vid = self.repo.cash.post(amount=SIGN[kind] * amount, method=method, category=kind,
                                      ref_type="voucher", ref_id="", user_id=actor.id, note=note)
            self.audit(actor, "create", "cash_ledger", vid, new=self.repo.cash.get(vid))
        return vid

    def reverse_voucher(self, actor: User, voucher_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            row = self.found(self.repo.cash, voucher_id, "phiếu")
            if row["ref_type"] != "voucher":
                raise v.AppError("Chỉ hủy được phiếu thu/chi nhập tay.")
            if self.db.one("SELECT 1 AS x FROM cash_ledger WHERE ref_type='reversal' AND ref_id=?",
                           (str(voucher_id),)):
                raise v.AppError("Phiếu này đã được hủy.")
            self.repo.cash.post(amount=-row["amount"], method=row["method"], category=row["category"],
                                ref_type="reversal", ref_id=voucher_id, user_id=actor.id,
                                note=f"Hủy phiếu #{voucher_id}")
            self.audit(actor, "reverse", "cash_ledger", voucher_id, old=row)

    def cash_entries(self, search: str = "", limit: int = 100) -> list[dict]:
        like = f"%{search.strip()}%"
        return self.db.query(
            "SELECT c.*, u.full_name AS user FROM cash_ledger c JOIN users u ON u.id=c.user_id "
            "WHERE c.note LIKE ? OR c.at LIKE ? ORDER BY c.id DESC LIMIT ?", (like, like, limit))

    def balances(self) -> dict:
        return {"cash": self.repo.cash.balance("cash"), "bank": self.repo.cash.balance("bank")}

    # ----- Chốt ca -----
    def shift_summary(self) -> dict:
        last = self.db.one("SELECT * FROM shifts ORDER BY id DESC LIMIT 1")
        after, opening = (last["last_cash_id"], last["counted"]) if last else (0, 0)
        moved = self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM cash_ledger WHERE id>? AND method='cash'",
                               (after,))
        return {"opening": opening, "moved": moved, "expected": opening + moved}

    def close_shift(self, actor: User, counted, note: str = "") -> int:
        counted = v.integer(counted, "Tiền mặt đếm được")
        with self.db.transaction():
            actor = self.require(actor)
            summary = self.shift_summary()
            diff = counted - summary["expected"]
            if diff:  # đưa số dư quỹ về đúng số tiền đếm được, vẫn giữ vết chênh lệch
                self.repo.cash.post(amount=diff, method="cash", category="shift_diff", ref_type="shift",
                                    ref_id="", user_id=actor.id, note="Chênh lệch chốt ca")
            sid = self.repo.shifts.insert(
                closed_at=now(), opening=summary["opening"], expected=summary["expected"], counted=counted,
                last_cash_id=self.db.scalar("SELECT COALESCE(MAX(id),0) FROM cash_ledger"),
                note=str(note or "").strip()[:200], user_id=actor.id)
            self.audit(actor, "close_shift", "shifts", sid, new=self.repo.shifts.get(sid))
        return diff


class DepreciationService(BaseService):
    def __init__(self, db):
        super().__init__(db)
        self.catalog = CatalogService(db)

    def write_off(self, actor: User, product_id: int, qty, kind: str, note: str) -> int:
        if kind not in ("damaged", "expired"):
            raise v.AppError("Chọn hư hỏng hoặc hết hạn.")
        qty = v.integer(qty, "Số lượng", 1, 10**7)
        note = v.required(note, "Ghi chú", 300)
        with self.db.transaction():
            actor = self.require(actor)
            product = self.found(self.repo.products, product_id, "sản phẩm")
            did = self.repo.depreciation.insert(
                kind=kind, product_id=product_id, qty=qty, amount=qty * product["cost_price"],
                note=note, user_id=actor.id, at=now())
            self.catalog.move_stock(actor, product_id, -qty, "writeoff", did, note)
            self.audit(actor, "create", "depreciation", did, new=self.repo.depreciation.get(did))
        return did

    def cancel_entry(self, actor: User, entry_id: int) -> None:
        """Hủy dòng khấu hao nhập sai; hàng hóa được trả lại kho."""
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.depreciation, entry_id, "dòng khấu hao")
            if old["return_item_id"]:
                raise v.AppError("Dòng này sinh từ phiếu đổi/trả. Hãy sửa phiếu đó.")
            if old["product_id"]:
                self.catalog.move_stock(actor, old["product_id"], old["qty"], "writeoff_reverse",
                                        entry_id, "Hủy khấu hao")
            self.repo.depreciation.delete(entry_id)
            self.audit(actor, "delete", "depreciation", entry_id, old=old)

    def delete_asset(self, actor: User, asset_id: int) -> None:
        with self.db.transaction():
            actor = self.require(actor)
            old = self.found(self.repo.assets, asset_id, "tài sản")
            if self.db.one("SELECT 1 AS x FROM depreciation WHERE asset_id=?", (asset_id,)):
                raise v.AppError("Tài sản đã trích khấu hao. Hãy hủy các dòng khấu hao trước.")
            self.repo.assets.delete(asset_id)
            self.audit(actor, "delete", "assets", asset_id, old=old)

    def add_asset(self, actor: User, name: str, cost, salvage, months, start_date: str) -> int:
        name = v.required(name, "Tên tài sản", 100)
        cost = v.integer(cost, "Nguyên giá", 1)
        salvage = v.integer(salvage or 0, "Giá trị thu hồi", 0, cost - 1)
        months = v.integer(months, "Số tháng khấu hao", 1, 600)
        start_date = v.iso_date(start_date, "Ngày sử dụng")
        with self.db.transaction():
            actor = self.require(actor)
            aid = self.repo.assets.insert(name=name, cost=cost, salvage=salvage, months=months,
                                          start_date=start_date)
            self.audit(actor, "create", "assets", aid, new=self.repo.assets.get(aid))
        return aid

    def post_month(self, actor: User, period: str) -> int:
        """Trích khấu hao đường thẳng cho một tháng YYYY-MM. Chạy lại không bị trùng."""
        v.iso_date(f"{period}-01", "Kỳ (YYYY-MM)")
        if period > date.today().strftime("%Y-%m"):
            raise v.AppError("Không trích khấu hao cho tháng tương lai.")
        count = 0
        try:
            with self.db.transaction():
                actor = self.require(actor)
                for asset in self.repo.assets.all():
                    start = asset["start_date"][:7]
                    index = (int(period[:4]) - int(start[:4])) * 12 + int(period[5:]) - int(start[5:])
                    if not 0 <= index < asset["months"]:
                        continue
                    if self.db.one("SELECT 1 AS x FROM depreciation WHERE asset_id=? AND period=?",
                                   (asset["id"], period)):
                        continue
                    base = asset["cost"] - asset["salvage"]
                    amount = base // asset["months"]
                    if index == asset["months"] - 1:  # tháng cuối nhận phần dư
                        amount = base - amount * (asset["months"] - 1)
                    did = self.repo.depreciation.insert(
                        kind="asset", asset_id=asset["id"], amount=amount, period=period,
                        note=f"{asset['name']} kỳ {period}", user_id=actor.id,
                        at=min(now(), f"{period}-28 00:00:00"))
                    self.audit(actor, "create", "depreciation", did, new=self.repo.depreciation.get(did))
                    count += 1
        except sqlite3.IntegrityError:
            raise v.AppError("Kỳ này đã được trích khấu hao.") from None
        return count

    def entries(self, kind: str | None = None, limit: int = 200) -> list[dict]:
        where = "WHERE d.kind=?" if kind else ""
        return self.db.query(
            "SELECT d.*, COALESCE(p.name,a.name) AS item, u.full_name AS user FROM depreciation d "
            "LEFT JOIN products p ON p.id=d.product_id LEFT JOIN assets a ON a.id=d.asset_id "
            f"JOIN users u ON u.id=d.user_id {where} ORDER BY d.at DESC, d.id DESC LIMIT ?",
            (*([kind] if kind else []), limit))
