"""Tổng quan: thẻ KPI, biểu đồ cột, tỷ giá."""
import asyncio
from datetime import date, timedelta

import flet as ft

from services.validators import vnd

from ..widgets import BaseView, table


def kpi(label: str, value: str, icon) -> ft.Control:
    return ft.Container(
        ft.Card(ft.Container(ft.Column([ft.Icon(icon), ft.Text(label), ft.Text(value, size=20, weight=ft.FontWeight.BOLD)],
                                       spacing=4), padding=14)),
        col={"xs": 12, "sm": 6, "md": 4, "xl": 3})


def bar_chart(rows: list[dict]) -> ft.Control:
    top = max([abs(r["value"]) for r in rows] + [1])
    return ft.Column([
        ft.Row([ft.Text(str(r["label"]), width=110, size=12, max_lines=2),
                ft.Container(ft.ProgressBar(value=max(r["value"], 0) / top, bar_height=14), expand=True),
                ft.Text(vnd(r["value"]), width=110, size=12, text_align=ft.TextAlign.RIGHT)])
        for r in rows], spacing=8) if rows else ft.Text("Chưa có dữ liệu trong kỳ.", italic=True)


class DashboardView(BaseView):
    name = "Tổng quan"
    icon = ft.Icons.DASHBOARD

    def content(self):
        today = date.today()
        month_start = today.replace(day=1).isoformat()
        now = self.s.reports.summary(today.isoformat(), today.isoformat())
        month = self.s.reports.summary(month_start, today.isoformat())
        cash = self.s.finance.balances()
        cards = ft.ResponsiveRow([
            kpi("Doanh thu hôm nay", vnd(now["revenue"]), ft.Icons.TODAY),
            kpi("Số đơn hôm nay", str(now["orders"]), ft.Icons.RECEIPT),
            kpi("Doanh thu tháng", vnd(month["revenue"]), ft.Icons.TRENDING_UP),
            kpi("Lợi nhuận ròng tháng", vnd(month["net_profit"]), ft.Icons.SAVINGS),
            kpi("Quỹ tiền mặt", vnd(cash["cash"]), ft.Icons.PAYMENTS),
            kpi("Tiền ngân hàng", vnd(cash["bank"]), ft.Icons.ACCOUNT_BALANCE),
            kpi("Khách đang nợ", vnd(month["debt"]), ft.Icons.PEOPLE),
            kpi("Sản phẩm sắp hết", str(self.s.catalog.low_stock_count()), ft.Icons.WARNING),
        ])
        days = self.s.reports.grouped("day", (today - timedelta(days=6)).isoformat(), today.isoformat())
        low, _ = self.s.catalog.search(state="out", limit=10)
        more, _ = self.s.catalog.search(state="low", limit=10)
        rates_box = ft.Column([ft.Text("Bấm nút để lấy tỷ giá (hữu ích khi nhập hàng ngoại).")])

        async def load_rates():
            # Gọi mạng ở luồng phụ để giao diện không bị đứng.
            result = await asyncio.to_thread(self.s.rates.rates)
            note = {"api": "vừa cập nhật", "cache": "từ bộ nhớ đệm",
                    "stale": "MẤT KẾT NỐI, đang dùng dữ liệu cũ"}[result["source"]]
            rates_box.controls = [ft.Text(f"{note} ({result['fetched_at']})")] + [
                ft.Text(f"1 {code} = {value:,.2f} VND") for code, value in result["vnd_per"].items()]

        return [cards,
                ft.Text("Doanh thu 7 ngày gần nhất", weight=ft.FontWeight.BOLD), bar_chart(days),
                ft.Text("Cảnh báo tồn kho", weight=ft.FontWeight.BOLD),
                table(["Mã", "Tên", "Tồn", "Tối thiểu"],
                      [[p["code"], p["name"], p["stock"], p["min_stock"]] for p in low + more], (2, 3)),
                ft.Text("Tỷ giá ngoại tệ (open.er-api.com)", weight=ft.FontWeight.BOLD),
                self.button("Lấy tỷ giá", load_rates, ft.Icons.CURRENCY_EXCHANGE), rates_box]
