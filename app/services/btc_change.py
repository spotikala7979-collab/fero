from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from app.core.logging import get_logger

BTC_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
SYMBOL = "BTCUSDT"
INTERVAL = "1m"
LIMIT = 17          # 15 tarihsel + 1 son kapanan + 1 şu an açık (atılır)
CACHE_SECONDS = 8.0

logger = get_logger(__name__)


def _empty_status(error: str | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "symbol": SYMBOL,
        "price": None,
        "change_5m": None,
        "change_15m": None,
        "updated_at": None,
        "source": "binance-futures-klines",
        "error": error,
    }


class BtcChangeService:
    """Small cached reader for BTCUSDT short-window percentage changes.

    This intentionally lives in the API process rather than the radar/whale
    workers because it is a lightweight UI indicator, not part of signal state.
    """

    def __init__(self, cache_seconds: float = CACHE_SECONDS) -> None:
        self.cache_seconds = cache_seconds
        self._lock = threading.RLock()
        self._cache: dict[str, Any] = _empty_status("Not loaded yet")
        self._cache_ts = 0.0

    def get_status(self) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            if now - self._cache_ts < self.cache_seconds:
                return dict(self._cache)

        fresh = self._fetch_status()
        with self._lock:
            self._cache = fresh
            self._cache_ts = time.time()
            return dict(self._cache)

    def _fetch_status(self) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.get(
                    BTC_KLINES_URL,
                    params={"symbol": SYMBOL, "interval": INTERVAL, "limit": LIMIT},
                )
                response.raise_for_status()
                payload = response.json()
            return self._parse_klines(payload)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            logger.warning("BTC change fetch failed: %s", msg)
            return _empty_status(msg)

    def _parse_klines(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, list) or len(payload) < LIMIT:
            return _empty_status("Unexpected Binance kline payload")

        try:
            # payload[-1] henüz kapanmamış (açık) mum — kullanma
            # payload[-2] = son kapanan mum → güncel fiyat olarak kullan
            current_price = float(payload[-2][4])
            ref_5m = float(payload[-7][4])   # 5 kapanan mum öncesi
            ref_15m = float(payload[-17][4]) # 15 kapanan mum öncesi
            updated_at_ms = int(payload[-2][6])  # son kapanan mumun close_time
        except (TypeError, ValueError, IndexError) as exc:
            return _empty_status(f"Malformed Binance kline payload: {exc}")

        def pct_change(reference: float) -> float | None:
            if reference <= 0:
                return None
            return ((current_price - reference) / reference) * 100.0

        return {
            "ok": True,
            "symbol": SYMBOL,
            "price": current_price,
            "change_5m": pct_change(ref_5m),
            "change_15m": pct_change(ref_15m),
            "updated_at": updated_at_ms,
            "source": "binance-futures-klines",
            "error": None,
        }


btc_change_service = BtcChangeService()
