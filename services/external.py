"""Tỷ giá ngoại tệ từ API ngoài, có cache trong bảng api_cache."""
import json
import urllib.error
import urllib.request
from datetime import datetime

from config import API_CACHE_TTL_SECONDS, RATE_API_URL
from repositories import now

from .base import BaseService
from .validators import AppError


def http_get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "quanly-cuahang/1.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.load(response)


class ExchangeRateService(BaseService):
    KEY = "rates_usd"

    def __init__(self, db, fetcher=http_get_json):
        super().__init__(db)
        self.fetcher = fetcher

    def rates(self, force: bool = False) -> dict:
        """Trả {'vnd_per': {...}, 'fetched_at', 'source': 'api'|'cache'|'stale', 'error'}."""
        cached = self.db.one("SELECT * FROM api_cache WHERE key=?", (self.KEY,))
        if cached and not force:
            age = (datetime.now() - datetime.fromisoformat(cached["fetched_at"])).total_seconds()
            if age < API_CACHE_TTL_SECONDS:
                return self._result(json.loads(cached["payload"]), cached["fetched_at"], "cache")
        try:
            data = self.fetcher(RATE_API_URL)
            raw = data["rates"]
            vnd = float(raw["VND"])
            payload = {c: round(vnd / float(raw[c]), 2) for c in ("USD", "EUR", "CNY", "JPY", "THB")
                       if float(raw.get(c, 0)) > 0}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as err:
            if cached:
                return self._result(json.loads(cached["payload"]), cached["fetched_at"], "stale", str(err))
            raise AppError(f"Không lấy được tỷ giá và chưa có dữ liệu lưu sẵn: {err}") from None
        stamp = now()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO api_cache(key,payload,fetched_at) VALUES(?,?,?) ON CONFLICT(key) "
                "DO UPDATE SET payload=excluded.payload, fetched_at=excluded.fetched_at",
                (self.KEY, json.dumps(payload), stamp))
        return self._result(payload, stamp, "api")

    @staticmethod
    def _result(rates, stamp, source, error=None):
        return {"vnd_per": rates, "fetched_at": stamp, "source": source, "error": error}
