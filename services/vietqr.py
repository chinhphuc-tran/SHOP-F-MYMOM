"""Tạo mã QR chuyển khoản theo chuẩn VietQR (EMVCo), không cần Internet."""
import io

from .validators import AppError, fold

# Mã BIN theo danh sách của Ngân hàng Nhà nước Việt Nam.
BANKS = {
    "970436": "Vietcombank", "970415": "VietinBank", "970418": "BIDV", "970405": "Agribank",
    "970407": "Techcombank", "970422": "MB Bank", "970416": "ACB", "970432": "VPBank",
    "970423": "TPBank", "970403": "Sacombank", "970437": "HDBank", "970441": "VIB",
    "970443": "SHB", "970448": "OCB", "970426": "MSB", "970440": "SeABank", "970431": "Eximbank",
    "970449": "LPBank", "970428": "Nam A Bank", "970425": "ABBANK", "970429": "SCB",
    "970409": "BacABank", "970412": "PVcomBank", "970438": "BaoVietBank", "970452": "KienLongBank",
    "970433": "VietBank", "970427": "VietABank", "970454": "BVBank (Bản Việt)", "970419": "NCB",
    "970430": "PG Bank", "970400": "SaigonBank", "970446": "Co-opBank", "970424": "Shinhan Bank",
    "970457": "Woori Bank",
}


def ascii_text(text: str, limit: int) -> str:
    """Không dấu, chỉ giữ chữ, số, khoảng trắng."""
    plain = fold(text).upper()
    return "".join(c for c in plain if c.isascii() and (c.isalnum() or c == " "))[:limit].strip()


def _field(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def crc16(data: str) -> str:
    """CRC-16/CCITT-FALSE."""
    crc = 0xFFFF
    for byte in data.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return f"{crc:04X}"


def payload(bin_code: str, account: str, amount: int = 0, content: str = "") -> str:
    if bin_code not in BANKS or not account:
        raise AppError("Chưa cấu hình tài khoản ngân hàng.")
    merchant = (_field("00", "A000000727")
                + _field("01", _field("00", bin_code) + _field("01", account))
                + _field("02", "QRIBFTTA"))
    data = _field("00", "01") + _field("01", "12" if amount else "11") + _field("38", merchant)
    data += _field("53", "704")
    if amount:
        data += _field("54", str(int(amount)))
    data += _field("58", "VN")
    content = ascii_text(content, 25)
    if content:
        data += _field("62", _field("08", content))
    data += "6304"
    return data + crc16(data)


def png(data: str, scale: int = 8) -> bytes:
    import segno
    out = io.BytesIO()
    segno.make(data, error="m", micro=False).save(out, kind="png", scale=scale, border=4)
    return out.getvalue()


def for_shop(settings, amount: int, content: str) -> tuple[str, list[str]] | None:
    """(chuỗi QR, dòng chú thích) theo tài khoản của tiệm; None nếu chưa cấu hình."""
    bin_code, account = settings.get("bank_bin"), settings.get("bank_account")
    if bin_code not in BANKS or not account:
        return None
    caption = [f"{BANKS[bin_code]} - {account}", settings.get("bank_holder")]
    if amount:
        caption.append(f"Số tiền: {amount:,}".replace(",", ".") + " đ")
    note = ascii_text(content, 25)
    if note:
        caption.append(f"Nội dung: {note}")
    return payload(bin_code, account, amount, content), [c for c in caption if c]
