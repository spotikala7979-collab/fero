"""
Liquidation Service — CoinGlass Extension Bridge (öncelikli) + Binance Stream (fallback)

Extension /coinglass-liquidations POST → bridge_store güncellenir
UI /api/liquidations GET → bridge varsa onu, yoksa Binance stream'i döner
"""
from __future__ import annotations

import asyncio
import json
import ssl
import sys
import threading
import time
from collections import deque
from typing import Any

import websockets

from app.core.logging import get_logger

STREAM_URL    = "wss://fstream.binance.com/market/ws/!forceOrder@arr"
WINDOW_SEC    = 3600
RECONNECT_DELAY = 5
BRIDGE_TTL    = 45  # saniye — bu kadar sessizlik = extension bağlı değil

logger = get_logger(__name__)


# ── Bridge Store (extension → bot) ──────────────────────────────────────────
class _BridgeStore:
    def __init__(self):
        self._lock   = threading.RLock()
        self._data: dict | None = None
        self._ts: float = 0

    def update(self, payload: dict) -> None:
        with self._lock:
            self._data = payload
            self._ts   = time.time()

    def get(self) -> tuple[bool, dict | None]:
        """(is_live, data)"""
        with self._lock:
            age = time.time() - self._ts
            if self._data and age < BRIDGE_TTL:
                return True, self._data
            return False, self._data


bridge_store = _BridgeStore()


def _make_ssl_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class LiquidationService:

    def __init__(self) -> None:
        self._lock   = threading.RLock()
        self._events: deque[tuple[float, float, str]] = deque()
        self._live   = False
        self._last_error: str | None = None
        self._started = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with threading.Lock():
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_in_thread, name="liq-engine", daemon=True
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        with self._lock:
            self._live = False

    def get_status(self) -> dict[str, Any]:
        # CoinGlass extension öncelikli
        bridge_live, bridge_data = bridge_store.get()
        if bridge_live and bridge_data:
            return {
                "live":       True,
                "source":     "coinglass_extension",
                "total_1h":   bridge_data.get("total_usd"),
                "long_1h":    bridge_data.get("long_usd"),
                "short_1h":   bridge_data.get("short_usd"),
                "last_error": None,
            }

        # Fallback: Binance stream
        now    = time.time()
        cutoff = now - WINDOW_SEC
        with self._lock:
            while self._events and self._events[0][0] < cutoff:
                self._events.popleft()
            total = sum(e[1] for e in self._events)
            longs = sum(e[1] for e in self._events if e[2] == "LONG")
            shorts= sum(e[1] for e in self._events if e[2] == "SHORT")
            live  = self._live
            err   = self._last_error
        return {
            "live":       live,
            "source":     "binance_stream",
            "total_1h":   total,
            "long_1h":    longs,
            "short_1h":   shorts,
            "last_error": err,
        }

    def _run_in_thread(self) -> None:
        loop = asyncio.SelectorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._run())
        finally:
            loop.close()

    async def _run(self) -> None:
        ssl_ctx = _make_ssl_ctx()
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(
                    STREAM_URL, ssl=ssl_ctx,
                    ping_interval=20, ping_timeout=10, close_timeout=5,
                ) as ws:
                    with self._lock:
                        self._live       = True
                        self._last_error = None
                    async for raw in ws:
                        if self._stop_event.is_set():
                            return
                        self._handle(raw)
            except Exception as exc:
                with self._lock:
                    self._live       = False
                    self._last_error = f"{type(exc).__name__}: {exc}"
            if not self._stop_event.is_set():
                await asyncio.sleep(RECONNECT_DELAY)

    def _handle(self, raw):
        try:
            msg = json.loads(raw)
        except Exception:
            return
        if isinstance(msg, dict) and "data" in msg:
            msg = msg["data"]
        if isinstance(msg, dict):
            self._process(msg)
        elif isinstance(msg, list):
            for m in msg:
                if isinstance(m, dict):
                    self._process(m)

    def _process(self, msg: dict) -> None:
        if msg.get("e") != "forceOrder":
            return
        o = msg.get("o", {})
        try:
            usd  = float(o["q"]) * float(o["ap"])
            ts   = int(o["T"]) / 1000.0
            side = "LONG" if o.get("S") == "SELL" else "SHORT"
        except (KeyError, TypeError, ValueError):
            return
        with self._lock:
            self._events.append((ts, usd, side))


liquidation_service = LiquidationService()
