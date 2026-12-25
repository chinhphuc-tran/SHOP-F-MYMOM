"""Tổng hợp doanh thu - lợi nhuận và xuất CSV/Excel/PDF."""
import csv
import io

from . import validators as v
from .base import BaseService


class ReportService(BaseService):
    def summary(self, start: str, end: str) -> dict:
        """Doanh thu không gồm thuế. Lãi ròng = DT thuần - giá vốn - chi phí - khấu hao + thu khác."""
        start, end = v.iso_date(start, "Từ ngày"), v.iso_date(end, "Đến ngày")
        if start > end:
            raise v.AppError("'Từ ngày' phải trước 'Đến ngày'.")
        p = (start, end + " 23:59:59")
        sales = self.db.one(
            "SELECT COALESCE(SUM(total-tax),0) AS gross, COUNT(*) AS n FROM orders "
            "WHERE status='active' AND created_at BETWEEN ? AND ?", p)
        returned = self.db.scalar(
            "SELECT COALESCE(SUM(refund_total-tax_refund),0) FROM returns WHERE created_at BETWEEN ? AND ?", p)
        cogs = self.db.scalar(
            "SELECT COALESCE(SUM(i.qty*i.cost),0) FROM order_items i JOIN orders o ON o.id=i.order_id "
            "WHERE o.status='active' AND o.created_at BETWEEN ? AND ?", p)
        cogs_back = self.db.scalar(
            "SELECT COALESCE(SUM(ri.qty*i.cost),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id "
            "JOIN order_items i ON i.id=ri.order_item_id WHERE r.created_at BETWEEN ? AND ?", p)
        cash = {r["category"]: r["s"] for r in self.db.query(
            "SELECT category, SUM(amount) AS s FROM cash_ledger WHERE at BETWEEN ? AND ? GROUP BY category", p)}
        dep = self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM depreciation WHERE at BETWEEN ? AND ?", p)
        revenue = sales["gross"] - returned
        cost = cogs - cogs_back
        diff = cash.get("shift_diff", 0)  # thiếu quỹ là chi phí, thừa quỹ là thu khác
        expense = -cash.get("expense", 0) - min(diff, 0)
        other = cash.get("income", 0) + max(diff, 0)
        net = revenue - cost - expense - dep + other
        return {"orders": sales["n"], "revenue": revenue, "cogs": cost, "gross_profit": revenue - cost,
                "expense": expense, "depreciation": dep, "other_income": other, "net_profit": net,
                "margin": round(net * 100 / revenue, 1) if revenue else 0.0,
                "debt": self.db.scalar("SELECT COALESCE(SUM(amount),0) FROM debt_ledger")}

    def grouped(self, by: str, start: str, end: str) -> list[dict]:
        """by: 'day' | 'month' | 'category' | 'staff' | 'customer_debt'."""
        start, end = v.iso_date(start, "Từ ngày"), v.iso_date(end, "Đến ngày")
        if by == "customer_debt":
            return self.db.query(
                "SELECT c.name AS label, SUM(d.amount) AS value FROM debt_ledger d JOIN customers c "
                "ON c.id=d.customer_id WHERE d.at<=? GROUP BY c.id HAVING value<>0 ORDER BY value DESC",
                (end + " 23:59:59",))
        keys = {"day": "substr(x.at,1,10)", "month": "substr(x.at,1,7)",
                "category": "COALESCE(c.name,'(Chưa phân nhóm)')", "staff": "u.full_name"}
        if by not in keys:
            raise v.AppError("Kiểu nhóm không hợp lệ.")
        sql = f"""
        WITH x AS (
          SELECT o.created_at AS at, o.user_id, i.product_id,
                 i.price*i.qty*1.0*(o.total-o.tax)/NULLIF(o.subtotal,0) AS revenue, i.cost*i.qty AS cost
          FROM order_items i JOIN orders o ON o.id=i.order_id WHERE o.status='active'
          UNION ALL
          SELECT r.created_at, r.user_id, i.product_id,
                 -ri.refund*1.0*(r.refund_total-r.tax_refund)/NULLIF(r.refund_total,0), -ri.qty*i.cost
          FROM return_items ri JOIN returns r ON r.id=ri.return_id JOIN order_items i ON i.id=ri.order_item_id)
        SELECT {keys[by]} AS label, CAST(ROUND(COALESCE(SUM(x.revenue),0)) AS INTEGER) AS value,
               CAST(ROUND(COALESCE(SUM(x.revenue),0))-SUM(x.cost) AS INTEGER) AS profit
        FROM x JOIN users u ON u.id=x.user_id JOIN products p ON p.id=x.product_id
        LEFT JOIN categories c ON c.id=p.category_id
        WHERE x.at BETWEEN ? AND ? GROUP BY label ORDER BY {'label' if by in ('day', 'month') else 'value DESC'}"""
        return self.db.query(sql, (start, end + " 23:59:59"))

    def table(self, by: str, start: str, end: str) -> list[list]:
        s = self.summary(start, end)
        names = {"revenue": "Doanh thu thuần", "cogs": "Giá vốn", "gross_profit": "Lãi gộp",
                 "expense": "Chi phí", "depreciation": "Khấu hao", "other_income": "Thu khác",
                 "net_profit": "Lợi nhuận ròng", "debt": "Công nợ hiện tại"}
        rows = [["Báo cáo", f"{start} đến {end}"], *[[label, s[key]] for key, label in names.items()], []]
        data = self.grouped(by, start, end)
        with_profit = by != "customer_debt"
        rows.append(["Nhóm", "Doanh thu" if with_profit else "Công nợ"] + (["Lãi gộp"] if with_profit else []))
        rows += [[r["label"], r["value"]] + ([r["profit"]] if with_profit else []) for r in data]
        return rows


def _safe(cell):
    """Chặn chèn công thức khi mở CSV/Excel bằng phần mềm bảng tính."""
    if isinstance(cell, str) and cell[:1] in ("=", "+", "-", "@"):
        return "'" + cell
    return cell


def to_csv(rows: list[list]) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows([[_safe(c) for c in r] for r in rows])
    return out.getvalue().encode("utf-8-sig")


def to_xlsx(rows: list[list]) -> bytes:
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append([_safe(c) for c in row])
    sheet.column_dimensions["A"].width = 34
    sheet.column_dimensions["B"].width = 22
    sheet.column_dimensions["C"].width = 18
    for row in sheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, int):
                cell.number_format = "#,##0"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
