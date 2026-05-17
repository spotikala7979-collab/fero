from __future__ import annotations

import asyncio
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import RadarSettings, radar_settings
from app.core.logging import get_logger
from app.core.store import RadarStore, radar_store

TICKER_URL = "https://fapi.binance.com/fapi/v1/ticker/24hr"
logger = get_logger(__name__)


@dataclass(frozen=True)
class SignalCandidate:
    symbol: str
    price: float
    chg_main: float
    chg_ref: float
    volume: float
    signal_type: str
    mode: str


class RadarEngine:
    def __init__(self, store: RadarStore, settings: RadarSettings) -> None:
        self.store = store
        self.settings = settings
        self._started = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_in_thread, name="radar-engine", daemon=True)
            self._thread.start()
            logger.info("RadarEngine started")

    def stop(self, timeout: float = 5.0) -> None:
        with self._lock:
            if not self._started:
                return
            self._stop_event.set()
            thread = self._thread
            self._started = False
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        logger.info("RadarEngine stopped")

    def _run_in_thread(self) -> None:
        if sys.platform == "win32":
            loop = asyncio.SelectorEventLoop()
        else:
            loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self.run())
        finally:
            loop.close()

    async def run(self) -> None:
        logger.info("RadarEngine running in REST polling mode")
        async with httpx.AsyncClient(timeout=10) as client:
            while not self._stop_event.is_set():
                try:
                    response = await client.get(TICKER_URL)
                    response.raise_for_status()
                    payload = response.json()
                    if isinstance(payload, list):
                        self.process_ticker(payload)
                    else:
                        self.store.mark_error("Unexpected Binance ticker payload")
                except Exception as exc:
                    msg = f"{type(exc).__name__}: {exc}"
                    self.store.mark_error(msg)
                    logger.warning("Radar polling failed: %s", msg)
                await self._sleep(self.settings.poll_seconds)

    async def _sleep(self, seconds: float) -> None:
        end = time.time() + seconds
        while not self._stop_event.is_set() and time.time() < end:
            await asyncio.sleep(min(0.2, max(0.0, end - time.time())))

    def process_ticker(self, data: list[dict[str, Any]]) -> None:
        now = time.time()
        self.store.mark_heartbeat(total_pairs=len(data))
        for item in data:
            symbol = str(item.get("symbol", ""))
            if not symbol.endswith("USDT"):
                continue
            try:
                price = float(item["lastPrice"])
                quote_volume = float(item["quoteVolume"])
            except (KeyError, TypeError, ValueError):
                logger.debug("Skipping malformed ticker item: %r", item)
                continue
            self.store.add_tick(symbol, now, price, quote_volume)
            candidate = self.evaluate_symbol(symbol, now)
            if candidate:
                self.store.add_signal(
                    symbol=candidate.symbol,
                    price=candidate.price,
                    chg_main=candidate.chg_main,
                    chg_ref=candidate.chg_ref,
                    volume=candidate.volume,
                    signal_type=candidate.signal_type,
                    mode=candidate.mode,
                    cooldown_seconds=self.settings.signal_cooldown_seconds,
                )

    def evaluate_symbol(self, symbol: str, now: float) -> SignalCandidate | None:
        hist = self.store.history_snapshot(symbol)
        if len(hist) < 20:
            return None

        current = hist[-1]
        data_age_seconds = now - hist[0][0]
        past_1m = next((x for x in hist if now - x[0] <= 60), hist[0])
        past_3m = next((x for x in hist if now - x[0] <= self.settings.tri_window), hist[0])

        if past_1m[1] == 0 or past_3m[1] == 0:
            return None

        c1 = ((current[1] - past_1m[1]) / past_1m[1]) * 100
        c3 = ((current[1] - past_3m[1]) / past_3m[1]) * 100
        vol_1m = current[2] - past_1m[2]
        vol_3m = current[2] - past_3m[2]

        if abs(c1) >= self.settings.fast_strike_chg and vol_1m >= self.settings.fast_strike_min_vol_1m:
            return SignalCandidate(
                symbol=symbol,
                price=current[1],
                chg_main=c1,
                chg_ref=0.0,
                volume=vol_1m,
                signal_type="PUMP" if c1 > 0 else "DUMP",
                mode="FLASH",
            )

        if vol_3m < self.settings.min_vol_3m or abs(c3) < self.settings.min_chg_3m:
            return None

        if data_age_seconds < self.settings.long_window:
            return None

        past_15m = hist[0]
        if past_15m[1] == 0:
            return None
        c15 = ((current[1] - past_15m[1]) / past_15m[1]) * 100
        consistent = (c3 > 0 and c15 > 0) or (c3 < 0 and c15 < 0)
        if consistent and abs(c15) >= self.settings.confirm_chg_15m:
            return SignalCandidate(
                symbol=symbol,
                price=current[1],
                chg_main=c3,
                chg_ref=c15,
                volume=vol_3m,
                signal_type="PUMP" if c3 > 0 else "DUMP",
                mode="CONFIRMED",
            )
        return None


radar_engine = RadarEngine(radar_store, radar_settings)
