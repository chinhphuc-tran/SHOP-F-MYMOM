"""Điểm chạy: `python main.py` (desktop), `python main.py --web` hoặc `flet run`."""
import argparse
import logging

import flet as ft

from app import main

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Quản lý hộ kinh doanh bán lẻ")
    parser.add_argument("--web", action="store_true", help="chạy bản web")
    parser.add_argument("--port", type=int, default=8550)
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 để máy khác trong LAN truy cập")
    args, _ = parser.parse_known_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.web:
        # no_cdn: phục vụ toàn bộ file web từ máy này, chạy được khi mất Internet.
        ft.run(main, view=ft.AppView.WEB_BROWSER, host=args.host, port=args.port, no_cdn=True)
    else:
        ft.run(main)
