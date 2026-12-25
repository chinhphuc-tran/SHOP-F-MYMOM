# Quản lý hộ kinh doanh bán lẻ (Python + Flet + SQLite)

## Cài đặt (Python 3.10 trở lên)

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS / Linux
pip install -r requirements.txt
```

## Chạy

```bash
python main.py                  # cửa sổ desktop (hoặc: flet run)
python main.py --web            # web tại http://127.0.0.1:8550
python main.py --web --host 0.0.0.0   # cho máy khác trong mạng LAN
```

Tài khoản **đầu tiên** đăng ký là Quản trị viên; các tài khoản sau là Nhân viên. Không có mật khẩu mặc định.

## Bắt đầu dùng

1. Dữ liệu & Cài đặt: nhập tên cửa hàng, thuế suất, máy in. Muốn xem thử thì bấm **Tạo lại dữ liệu mẫu**.
2. Chuyển sổ giấy: tải file mẫu, điền, rồi import sản phẩm (kèm tồn đầu kỳ) và khách (kèm nợ đầu kỳ).
   Quỹ đầu kỳ: Thu chi - Lập phiếu - "Góp vốn / số dư đầu kỳ". Ảnh sổ cũ: mục Chứng từ.
3. Bán hàng (màn hình mở đầu): bấm lần lượt các mặt hàng cần mua (bấm lại để tăng số lượng), chỉnh giỏ,
   bấm **THANH TOÁN**, chọn khách và cách trả, **Hoàn tất đơn**, in phiếu. Ô tìm kiếm: Enter để thêm vào giỏ.
   Trên điện thoại, giỏ hàng mở bằng thanh "Giỏ hàng" phía dưới.
4. Đổi/trả: ở Đơn hàng bấm ⋮ - **Đổi / trả hàng**. Hàng "còn bán được" nhập lại kho; hàng "hư hỏng" vào Khấu hao.
5. Cuối ca: Thu chi - **Chốt ca**.

## Lọc theo nhà cung cấp và nhóm

Cấp trên cùng của cây nhóm là **nhà cung cấp**; bên dưới là nhóm và nhóm con. Màn Bán hàng và Sản phẩm có
hai ô lọc: chọn nhà cung cấp thì ô nhóm chỉ còn nhóm của nhà cung cấp đó; chọn một nhóm thì gồm cả nhóm con.
Thêm ở **Sản phẩm & Kho - Thêm NCC / nhóm**. Khi import, cột `category` viết dạng `Nhà cung cấp > Nhóm > Nhóm con`.

## Mã QR chuyển khoản

1. Quản trị viên vào **Dữ liệu & Cài đặt**, chọn ngân hàng, nhập số tài khoản và tên chủ tài khoản,
   bấm **Lưu tài khoản**.
2. Bấm **Xem QR thử** và quét bằng app ngân hàng. Kiểm tra đúng ngân hàng, số tài khoản và **tên người nhận**
   trước khi dùng thật (ứng dụng không tra cứu được tài khoản có tồn tại hay không).
3. Khi thanh toán bằng Chuyển khoản, màn hình hiện QR kèm số tiền. Khi in bill có công tắc
   **In kèm mã QR chuyển khoản**: bật sẵn cho đơn chuyển khoản và ghi nợ, tắt sẵn cho đơn tiền mặt.

QR theo chuẩn VietQR, được tạo ngay trên máy (không cần mạng). Ứng dụng **không tự xác nhận tiền đã về**:
nhân viên phải kiểm tra trên app ngân hàng trước khi giao hàng. Máy in nhiệt ESC/POS cần hỗ trợ lệnh QR.

## Phân quyền

Nhân viên làm mọi nghiệp vụ. Chỉ Quản trị viên được **xóa tài khoản**, **xem nhật ký** và
**sửa tài khoản ngân hàng** nhận tiền.
Ngoài ra ba thao tác sau cũng chỉ dành cho Quản trị viên, để các quyền trên không bị lách:
khôi phục file sao lưu, tạo lại dữ liệu mẫu (cả hai thay đổi toàn bộ dữ liệu) và bật/tắt đăng ký.
Muốn mở cho nhân viên: sửa `StaffUser.ADMIN_ONLY` trong `models/entities.py`.

Đăng ký đang mở mặc định. Khi chạy web/LAN, hãy tạo xong tài khoản rồi **tắt đăng ký** trong Cài đặt.
Bản web chạy HTTP, không nên đưa thẳng ra Internet (cần HTTPS qua reverse proxy).

## Công thức và quy ước

- Tiền là số nguyên đồng; số lượng là số nguyên (chưa bán lẻ theo 0,5 kg - hãy đặt đơn vị là gram hoặc gói).
- Doanh thu thuần = tiền bán (không gồm thuế) - hàng trả.
- Lợi nhuận ròng = doanh thu thuần - giá vốn - chi phí - khấu hao + thu khác.
- Giá vốn bình quân gia quyền khi nhập hàng. Nhập hàng là tăng tồn kho, không tính vào chi phí.
- Sổ kho, quỹ, công nợ chỉ ghi thêm; sửa/hủy đơn sinh bút toán đảo.
- Chốt ca: chênh lệch so với sổ được ghi thành bút toán "Lệch quỹ" (thiếu = chi phí, thừa = thu khác).
  Nhập quỹ đầu kỳ trước lần chốt ca đầu tiên.
- Khấu hao tài sản theo đường thẳng; bấm "Trích khấu hao tháng" mỗi tháng.
- Thuế suất và trạng thái hóa đơn chỉ để theo dõi nội bộ. Ứng dụng **không phát hành hóa đơn điện tử**
  và không nộp tờ khai; hãy hỏi kế toán về nghĩa vụ thuế của hộ kinh doanh.

## In ấn

- **HTML**: mở hộp thoại in của trình duyệt (khổ 80 mm). **PDF**: khổ A5, có dấu tiếng Việt.
- **Máy in mặc định**: chỉ bản desktop (Windows dùng trình đọc PDF mặc định; macOS/Linux dùng `lp`).
- **Máy in nhiệt**: ESC/POS qua mạng (IP, cổng 9100), in **không dấu** để hợp mọi bảng mã.
  Máy in USB: lưu "File ESC/POS" rồi gửi bằng công cụ của hãng.

## Cấu trúc

```
main.py, app.py, config.py
models/        lớp dữ liệu; User -> AdminUser / StaffUser (kế thừa, đa hình)
repositories/  Database (trừu tượng) -> SqliteDatabase; Repository -> Ledger -> Stock/Cash/Debt
services/      nghiệp vụ, kiểm quyền, audit, in, sao lưu, import, API
ui/            BaseView (trừu tượng) và các màn hình
tests/         pytest
```

Dữ liệu ở `data/shop.db` (đổi bằng biến môi trường `SHOP_DATA_DIR`). Sao lưu ở `backups/`.

## Đổi sang PostgreSQL

Chưa có sẵn bản PostgreSQL. Cần: viết lớp con của `Database`; đổi tham số `?` thành `%s`;
dùng `RETURNING id`; chuyển DDL trong `repositories/schema.py`; thay `PRAGMA`, API sao lưu,
`substr`/`IFNULL` và các `except sqlite3...` tương ứng.

## Kiểm thử

```bash
python -m pytest -q
```

## Đóng gói bản chạy thử

Cần Flutter SDK (`flet build` tự tải ở lần đầu) và công cụ của nền tảng đích.

```bash
flet build windows     # chạy trên Windows
flet build apk         # Android
flet build web
```

Bản `flet build web` chạy Python ngay trong trình duyệt nên mỗi trình duyệt có dữ liệu riêng;
muốn nhiều máy dùng chung dữ liệu, chạy `python main.py --web` trên một máy chủ.
