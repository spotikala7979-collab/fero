from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from typing import Any

import websockets

from app.core.config import WhaleSettings, whale_settings
from app.core.logging import get_logger
from app.core.store import WhaleStore, whale_store

logger = get_logger(__name__)


class WhaleEngine:
    def __init__(self, store: WhaleStore, settings: WhaleSettings) -> None:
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
            self._thread = threading.Thread(target=self._run_in_thread, name="whale-engine", daemon=True)
            self._thread.start()
            logger.info("WhaleEngine started")

    def stop(self, timeout: float = 5.0) -> None:
        with self._lock:
            if not self._started:
                return
            self._stop_event.set()
            thread = self._thread
            self._started = False
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        self.store.set_connected(False)
        logger.info("WhaleEngine stopped")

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
        streams = "/".join([f"{symbol.lower()}@aggTrade" for symbol in self.settings.symbols])
        uri = f"wss://fstream.binance.com/market/stream?streams={streams}/!forceOrder@arr"
        logger.info("WhaleEngine connecting to %s symbols", len(self.settings.symbols))

        while not self._stop_event.is_set():
            try:
                async with websockets.connect(uri, ping_interval=20, ping_timeout=15, close_timeout=3) as ws:
                    self.store.set_connected(True)
                    logger.info("WhaleEngine websocket connected")
                    while not self._stop_event.is_set():
                        try:
                            packet_raw = await asyncio.wait_for(ws.recv(), timeout=2.0)
                        except asyncio.TimeoutError:
                            continue
                        self.process_packet(packet_raw)
            except Exception as exc:
                msg = f"{type(exc).__name__}: {exc}"
                self.store.mark_error(msg)
                logger.warning("Whale websocket failed: %s", msg)
                await self._sleep(self.settings.reconnect_seconds)

    async def _sleep(self, seconds: float) -> None:
        end = time.time() + seconds
        while not self._stop_event.is_set() and time.time() < end:
            await asyncio.sleep(min(0.2, max(0.0, end - time.time())))

    def process_packet(self, packet_raw: str) -> None:
        try:
            packet = json.loads(packet_raw)
        except json.JSONDecodeError:
            logger.debug("Skipping invalid websocket packet")
            return

        data = packet.get("data")
        stream = packet.get("stream", "")
        if data is None:
            return

        now = time.time()
        self.store.mark_sync(now)

        if "@aggTrade" in stream:
            self._process_trade_packet(data, now)
        elif "!forceOrder" in stream:
            self._process_force_order_packet(data, now)

    def _process_trade_packet(self, data: dict[str, Any], now: float) -> None:
        try:
            symbol = str(data["s"]).replace("USDT", "").upper()
            price = float(data["p"])
            volume_usdt = float(data["p"]) * float(data["q"])
        except (KeyError, TypeError, ValueError):
            logger.debug("Skipping malformed trade packet: %r", data)
            return

        self.store.add_trade(symbol, price, volume_usdt, now)
        self.check_signals(symbol, now)

    def _process_force_order_packet(self, data: Any, now: float) -> None:
        order_list = data if isinstance(data, list) else [data]
        for item in order_list:
            order = item.get("o") if isinstance(item, dict) else None
            if not order:
                continue
            try:
                volume_usdt = float(order["q"]) * float(order["p"])
                impact = 0.25 if order["S"] == "BUY" else -0.25
                symbol = str(order["s"]).replace("USDT", "").upper()
            except (KeyError, TypeError, ValueError):
                logger.debug("Skipping malformed liquidation packet: %r", order)
                continue
            self.process_event(symbol, volume_usdt, impact, "LIQ", now)

    def process_event(self, symbol: str, volume_usdt: float, impact: float, type_label: str, now: float) -> None:
        if volume_usdt < self.settings.min_vol_limit or abs(impact) < self.settings.min_impact:
            return
        self.store.upsert_event(
            symbol=symbol,
            volume_usdt=volume_usdt,
            impact=impact,
            type_label=type_label,
            streak_window=self.settings.streak_window,
            now=now,
        )

    def check_signals(self, symbol: str, now: float) -> None:
        buffer = self.store.compact_symbol_buffer(symbol, now, self.settings.lookback_window)
        if len(buffer) < 2:
            return
        start_p = buffer[0]["p"]
        end_p = buffer[-1]["p"]
        if start_p == 0:
            return
        impact = ((end_p - start_p) / start_p) * 100
        total_vol = sum(item["v"] for item in buffer)
        self.process_event(symbol, total_vol, impact, "SWEEP", now)


whale_engine = WhaleEngine(whale_store, whale_settings)
