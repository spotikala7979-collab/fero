"""State backends for live collectors.

The app can run with an in-memory store for local/single-process use or a Redis
store for the v3 architecture where API, radar worker, and whale worker run as
separate processes.
"""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Any, Deque, Protocol

from app.core.config import radar_settings, store_settings, whale_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

try:  # Redis is optional when STORE_BACKEND=memory.
    import redis
    from redis.exceptions import RedisError
except Exception:  # pragma: no cover - exercised only when redis package is absent.
    redis = None  # type: ignore[assignment]

    class RedisError(Exception):  # type: ignore[no-redef]
        pass


class RadarStoreProtocol(Protocol):
    backend_name: str

    def check_resets(self) -> None: ...
    def mark_heartbeat(self, total_pairs: int) -> None: ...
    def mark_error(self, message: str) -> None: ...
    def add_tick(self, symbol: str, ts: float, price: float, quote_volume: float) -> None: ...
    def history_snapshot(self, symbol: str) -> list[tuple[float, float, float]]: ...
    def add_signal(
        self,
        *,
        symbol: str,
        price: float,
        chg_main: float,
        chg_ref: float,
        volume: float,
        signal_type: str,
        mode: str,
        cooldown_seconds: int,
    ) -> bool: ...
    def status(self) -> dict[str, Any]: ...
    def health(self) -> dict[str, Any]: ...


class WhaleStoreProtocol(Protocol):
    backend_name: str

    def set_connected(self, connected: bool) -> None: ...
    def mark_sync(self, ts: float | None = None) -> None: ...
    def mark_error(self, message: str) -> None: ...
    def add_trade(self, symbol: str, price: float, volume_usdt: float, ts: float) -> None: ...
    def compact_symbol_buffer(self, symbol: str, now: float, lookback_window: float) -> list[dict[str, float]]: ...
    def upsert_event(
        self,
        *,
        symbol: str,
        volume_usdt: float,
        impact: float,
        type_label: str,
        streak_window: int,
        now: float,
    ) -> None: ...
    def status(self) -> dict[str, Any]: ...
    def health(self) -> dict[str, Any]: ...


class RadarStore:
    backend_name = "memory"

    def __init__(self, max_signals: int = 100, max_history: int = 1200) -> None:
        self.history: dict[str, Deque[tuple[float, float, float]]] = defaultdict(lambda: deque(maxlen=max_history))
        self.signals: Deque[dict[str, Any]] = deque(maxlen=max_signals)
        self.stats_hourly: dict[str, dict[str, int]] = {}
        self.stats_4h: dict[str, dict[str, int]] = {}
        self.last_signal_ts: dict[tuple[str, str, str], float] = {}
        self.lock = threading.RLock()
        self.last_heartbeat = 0.0
        self.total_pairs = 0
        self.last_error: str | None = None
        self.last_reset_hour = datetime.now().hour
        self.last_reset_4h_block = datetime.now().hour // 4

    def check_resets(self) -> None:
        now = datetime.now()
        if now.hour != self.last_reset_hour:
            self.stats_hourly.clear()
            self.last_reset_hour = now.hour
        if (now.hour // 4) != self.last_reset_4h_block:
            self.stats_4h.clear()
            self.last_reset_4h_block = now.hour // 4

    def mark_heartbeat(self, total_pairs: int) -> None:
        with self.lock:
            self.check_resets()
            self.last_heartbeat = time.time()
            self.total_pairs = total_pairs
            self.last_error = None

    def mark_error(self, message: str) -> None:
        with self.lock:
            self.last_error = message

    def add_tick(self, symbol: str, ts: float, price: float, quote_volume: float) -> None:
        with self.lock:
            self.history[symbol].append((ts, price, quote_volume))

    def history_snapshot(self, symbol: str) -> list[tuple[float, float, float]]:
        with self.lock:
            return list(self.history[symbol])

    def add_signal(
        self,
        *,
        symbol: str,
        price: float,
        chg_main: float,
        chg_ref: float,
        volume: float,
        signal_type: str,
        mode: str,
        cooldown_seconds: int,
    ) -> bool:
        now = time.time()
        sym_clean = symbol.replace("USDT", "")
        key = (sym_clean, signal_type, mode)
        with self.lock:
            last_ts = self.last_signal_ts.get(key, 0.0)
            if now - last_ts < cooldown_seconds:
                return False
            self.last_signal_ts[key] = now

            self.stats_hourly.setdefault(sym_clean, {"PUMP": 0, "DUMP": 0})
            self.stats_hourly[sym_clean][signal_type] += 1
            self.stats_4h.setdefault(sym_clean, {"PUMP": 0, "DUMP": 0})
            self.stats_4h[sym_clean][signal_type] += 1

            self.signals.appendleft(
                _radar_signal_payload(sym_clean, price, chg_main, chg_ref, volume, signal_type, mode,
                                      self.stats_4h[sym_clean]["PUMP"], self.stats_4h[sym_clean]["DUMP"])
            )
            return True

    def status(self) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            top = sorted(
                self.stats_hourly.items(),
                key=lambda x: x[1].get("PUMP", 0) + x[1].get("DUMP", 0),
                reverse=True,
            )[:5]
            return {
                "live": (now - self.last_heartbeat) < 15,
                "backend": self.backend_name,
                "last_heartbeat": self.last_heartbeat,
                "total_pairs": self.total_pairs,
                "signals": list(self.signals),
                "top_activity": [
                    {"symbol": sym, "pump": cnt.get("PUMP", 0), "dump": cnt.get("DUMP", 0)}
                    for sym, cnt in top
                ],
                "last_error": self.last_error,
            }

    def health(self) -> dict[str, Any]:
        return {"backend": self.backend_name, "ok": True}


class WhaleStore:
    backend_name = "memory"

    def __init__(self, max_events: int = 50) -> None:
        self.events: Deque[dict[str, Any]] = deque(maxlen=max_events)
        self.market_buffer: dict[str, Deque[dict[str, float]]] = defaultdict(deque)
        self.btc_buffer: Deque[float] = deque(maxlen=60)
        self.lock = threading.RLock()
        self.last_sync = 0.0
        self.is_connected = False
        self.last_error: str | None = None

    def set_connected(self, connected: bool) -> None:
        with self.lock:
            self.is_connected = connected
            if connected:
                self.last_error = None

    def mark_sync(self, ts: float | None = None) -> None:
        with self.lock:
            self.last_sync = ts or time.time()

    def mark_error(self, message: str) -> None:
        with self.lock:
            self.last_error = message
            self.is_connected = False

    def add_trade(self, symbol: str, price: float, volume_usdt: float, ts: float) -> None:
        with self.lock:
            if symbol.upper() == "BTC":
                self.btc_buffer.append(price)
            self.market_buffer[symbol.upper()].append({"p": price, "v": volume_usdt, "t": ts})

    def compact_symbol_buffer(self, symbol: str, now: float, lookback_window: float) -> list[dict[str, float]]:
        with self.lock:
            buffer = self.market_buffer.get(symbol.upper())
            if not buffer:
                return []
            while buffer and (now - buffer[0]["t"] > lookback_window):
                buffer.popleft()
            return list(buffer)

    def upsert_event(
        self,
        *,
        symbol: str,
        volume_usdt: float,
        impact: float,
        type_label: str,
        streak_window: int,
        now: float,
    ) -> None:
        raw_side = "BUY" if impact > 0 else "SELL"
        display_side = raw_side
        symbol = symbol.upper().replace("USDT", "")

        with self.lock:
            for event in self.events:
                if event["symbol"] == symbol and event["raw_side"] == raw_side and now - event["ts_last"] < streak_window:
                    event["vol_usdt"] = round(volume_usdt, 2)
                    event["impact"] = round(impact, 4)
                    event["hits"] += 1
                    event["time"] = datetime.now().strftime("%H:%M:%S")
                    event["ts_last"] = now
                    event["event_type"] = type_label
                    return

            self.events.appendleft(_whale_event_payload(symbol, volume_usdt, impact, type_label, now, 1))

    def status(self) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            btc_move = 0.0
            if len(self.btc_buffer) >= 2 and self.btc_buffer[0] != 0:
                btc_move = ((self.btc_buffer[-1] - self.btc_buffer[0]) / self.btc_buffer[0]) * 100
            return {
                "live": (now - self.last_sync) < 10 and self.is_connected,
                "backend": self.backend_name,
                "last_sync": self.last_sync,
                "btc_move": round(btc_move, 4),
                "events": list(self.events),
                "last_error": self.last_error,
            }

    def health(self) -> dict[str, Any]:
        return {"backend": self.backend_name, "ok": True}


class _RedisBase:
    backend_name = "redis"

    def __init__(self, prefix: str, url: str, socket_timeout: float = 2.0) -> None:
        self.prefix = prefix.rstrip(":")
        self.url = url
        self.socket_timeout = socket_timeout
        self._client: Any | None = None
        self._last_error: str | None = None

    def key(self, *parts: str) -> str:
        return ":".join([self.prefix, *parts])

    @property
    def client(self) -> Any:
        if redis is None:
            raise RedisError("redis package is not installed")
        if self._client is None:
            self._client = redis.Redis.from_url(
                self.url,
                decode_responses=True,
                socket_timeout=self.socket_timeout,
                socket_connect_timeout=self.socket_timeout,
                health_check_interval=30,
            )
        return self._client

    def _safe(self, operation: str, default: Any, func: Any) -> Any:
        try:
            result = func()
            self._last_error = None
            return result
        except RedisError as exc:
            self._last_error = f"{operation}: {type(exc).__name__}: {exc}"
            logger.warning("Redis operation failed: %s", self._last_error)
            return default

    def health(self) -> dict[str, Any]:
        def _ping() -> bool:
            return bool(self.client.ping())

        ok = bool(self._safe("ping", False, _ping))
        return {"backend": self.backend_name, "ok": ok, "error": self._last_error, "url": _safe_redis_url(self.url)}


class RedisRadarStore(_RedisBase):
    def __init__(self, prefix: str, url: str, socket_timeout: float, max_signals: int = 100, max_history: int = 1200) -> None:
        super().__init__(prefix, url, socket_timeout)
        self.max_signals = max_signals
        self.max_history = max_history

    def check_resets(self) -> None:
        # Redis stats are naturally bucketed by hour/4h keys, so no reset is required.
        return None

    def mark_heartbeat(self, total_pairs: int) -> None:
        def _op() -> None:
            self.client.hset(
                self.key("radar", "meta"),
                mapping={"last_heartbeat": time.time(), "total_pairs": total_pairs, "last_error": ""},
            )
            self.client.expire(self.key("radar", "meta"), 3600)

        self._safe("radar.mark_heartbeat", None, _op)

    def mark_error(self, message: str) -> None:
        def _op() -> None:
            self.client.hset(self.key("radar", "meta"), mapping={"last_error": message})
            self.client.expire(self.key("radar", "meta"), 3600)

        self._safe("radar.mark_error", None, _op)

    def add_tick(self, symbol: str, ts: float, price: float, quote_volume: float) -> None:
        key = self.key("radar", "history", symbol.upper())

        def _op() -> None:
            pipe = self.client.pipeline()
            pipe.rpush(key, json.dumps([ts, price, quote_volume], separators=(",", ":")))
            pipe.ltrim(key, -self.max_history, -1)
            pipe.expire(key, 3600)
            pipe.execute()

        self._safe("radar.add_tick", None, _op)

    def history_snapshot(self, symbol: str) -> list[tuple[float, float, float]]:
        key = self.key("radar", "history", symbol.upper())

        def _op() -> list[tuple[float, float, float]]:
            raw_items = self.client.lrange(key, 0, -1)
            out: list[tuple[float, float, float]] = []
            for raw in raw_items:
                try:
                    ts, price, quote_volume = json.loads(raw)
                    out.append((float(ts), float(price), float(quote_volume)))
                except (TypeError, ValueError, json.JSONDecodeError):
                    continue
            return out

        return self._safe("radar.history_snapshot", [], _op)

    def add_signal(
        self,
        *,
        symbol: str,
        price: float,
        chg_main: float,
        chg_ref: float,
        volume: float,
        signal_type: str,
        mode: str,
        cooldown_seconds: int,
    ) -> bool:
        sym_clean = symbol.upper().replace("USDT", "")
        cooldown_key = self.key("radar", "cooldown", sym_clean, signal_type, mode)
        now = datetime.now()
        hour_key = self.key("radar", "stats", "hour", now.strftime("%Y%m%d%H"))
        block_key = self.key("radar", "stats", "4h", f"{now.strftime('%Y%m%d')}{now.hour // 4}")
        signal_key = self.key("radar", "signals")

        def _op() -> bool:
            if not self.client.set(cooldown_key, "1", nx=True, ex=max(1, cooldown_seconds)):
                return False
            pipe = self.client.pipeline()
            pipe.hincrby(hour_key, f"{sym_clean}:{signal_type}", 1)
            pipe.expire(hour_key, 7200)
            pipe.hincrby(block_key, f"{sym_clean}:{signal_type}", 1)
            pipe.expire(block_key, 24 * 3600)
            pipe.execute()

            snap_p = int(self.client.hget(block_key, f"{sym_clean}:PUMP") or 0)
            snap_d = int(self.client.hget(block_key, f"{sym_clean}:DUMP") or 0)
            payload = _radar_signal_payload(sym_clean, price, chg_main, chg_ref, volume, signal_type, mode, snap_p, snap_d)
            pipe = self.client.pipeline()
            pipe.lpush(signal_key, json.dumps(payload, separators=(",", ":")))
            pipe.ltrim(signal_key, 0, self.max_signals - 1)
            pipe.expire(signal_key, 24 * 3600)
            pipe.execute()
            return True

        return bool(self._safe("radar.add_signal", False, _op))

    def status(self) -> dict[str, Any]:
        now_ts = time.time()
        now = datetime.now()
        meta_key = self.key("radar", "meta")
        hour_key = self.key("radar", "stats", "hour", now.strftime("%Y%m%d%H"))
        signal_key = self.key("radar", "signals")

        def _op() -> dict[str, Any]:
            meta = self.client.hgetall(meta_key)
            last_heartbeat = _float(meta.get("last_heartbeat"), 0.0)
            raw_stats = self.client.hgetall(hour_key)
            top_activity = _parse_radar_top(raw_stats)
            raw_signals = self.client.lrange(signal_key, 0, self.max_signals - 1)
            signals = [_json_or_none(item) for item in raw_signals]
            signals = [item for item in signals if isinstance(item, dict)]
            return {
                "live": (now_ts - last_heartbeat) < 15,
                "backend": self.backend_name,
                "last_heartbeat": last_heartbeat,
                "total_pairs": int(_float(meta.get("total_pairs"), 0)),
                "signals": signals,
                "top_activity": top_activity,
                "last_error": meta.get("last_error") or self._last_error,
            }

        return self._safe("radar.status", _empty_radar_status(self.backend_name, self._last_error), _op)


class RedisWhaleStore(_RedisBase):
    def __init__(self, prefix: str, url: str, socket_timeout: float, max_events: int = 50, max_buffer_age: int = 30) -> None:
        super().__init__(prefix, url, socket_timeout)
        self.max_events = max_events
        self.max_buffer_age = max_buffer_age

    def set_connected(self, connected: bool) -> None:
        def _op() -> None:
            mapping = {"is_connected": 1 if connected else 0}
            if connected:
                mapping["last_error"] = ""
            self.client.hset(self.key("whale", "meta"), mapping=mapping)
            self.client.expire(self.key("whale", "meta"), 3600)

        self._safe("whale.set_connected", None, _op)

    def mark_sync(self, ts: float | None = None) -> None:
        value = ts or time.time()

        def _op() -> None:
            self.client.hset(self.key("whale", "meta"), mapping={"last_sync": value})
            self.client.expire(self.key("whale", "meta"), 3600)

        self._safe("whale.mark_sync", None, _op)

    def mark_error(self, message: str) -> None:
        def _op() -> None:
            self.client.hset(self.key("whale", "meta"), mapping={"last_error": message, "is_connected": 0})
            self.client.expire(self.key("whale", "meta"), 3600)

        self._safe("whale.mark_error", None, _op)

    def add_trade(self, symbol: str, price: float, volume_usdt: float, ts: float) -> None:
        symbol_clean = symbol.upper().replace("USDT", "")
        key = self.key("whale", "buffer", symbol_clean)

        def _op() -> None:
            payload = json.dumps({"p": price, "v": volume_usdt, "t": ts}, separators=(",", ":"))
            pipe = self.client.pipeline()
            pipe.rpush(key, payload)
            pipe.ltrim(key, -300, -1)
            pipe.expire(key, self.max_buffer_age)
            if symbol_clean == "BTC":
                btc_key = self.key("whale", "btc")
                pipe.rpush(btc_key, price)
                pipe.ltrim(btc_key, -60, -1)
                pipe.expire(btc_key, 600)
            pipe.execute()

        self._safe("whale.add_trade", None, _op)

    def compact_symbol_buffer(self, symbol: str, now: float, lookback_window: float) -> list[dict[str, float]]:
        symbol_clean = symbol.upper().replace("USDT", "")
        key = self.key("whale", "buffer", symbol_clean)

        def _op() -> list[dict[str, float]]:
            raw_items = self.client.lrange(key, 0, -1)
            kept: list[dict[str, float]] = []
            for raw in raw_items:
                item = _json_or_none(raw)
                if not isinstance(item, dict):
                    continue
                try:
                    trade = {"p": float(item["p"]), "v": float(item["v"]), "t": float(item["t"])}
                except (KeyError, TypeError, ValueError):
                    continue
                if now - trade["t"] <= lookback_window:
                    kept.append(trade)
            # Keep Redis compact. Race-safe enough for short windows.
            pipe = self.client.pipeline()
            pipe.delete(key)
            if kept:
                pipe.rpush(key, *[json.dumps(item, separators=(",", ":")) for item in kept])
                pipe.expire(key, self.max_buffer_age)
            pipe.execute()
            return kept

        return self._safe("whale.compact_symbol_buffer", [], _op)

    def upsert_event(
        self,
        *,
        symbol: str,
        volume_usdt: float,
        impact: float,
        type_label: str,
        streak_window: int,
        now: float,
    ) -> None:
        symbol_clean = symbol.upper().replace("USDT", "")
        raw_side = "BUY" if impact > 0 else "SELL"
        key = self.key("whale", "events")

        def _op() -> None:
            raw_events = self.client.lrange(key, 0, self.max_events - 1)
            events = [item for item in (_json_or_none(raw) for raw in raw_events) if isinstance(item, dict)]
            for event in events:
                if event.get("symbol") == symbol_clean and event.get("raw_side") == raw_side and now - _float(event.get("ts_last"), 0) < streak_window:
                    event["vol_usdt"] = round(volume_usdt, 2)
                    event["impact"] = round(impact, 4)
                    event["hits"] = int(event.get("hits", 1)) + 1
                    event["time"] = datetime.now().strftime("%H:%M:%S")
                    event["ts_last"] = now
                    event["event_type"] = type_label
                    break
            else:
                events.insert(0, _whale_event_payload(symbol_clean, volume_usdt, impact, type_label, now, 1))
            events = events[: self.max_events]
            pipe = self.client.pipeline()
            pipe.delete(key)
            if events:
                pipe.rpush(key, *[json.dumps(item, separators=(",", ":")) for item in events])
                pipe.expire(key, 24 * 3600)
            pipe.execute()

        self._safe("whale.upsert_event", None, _op)

    def status(self) -> dict[str, Any]:
        now = time.time()
        meta_key = self.key("whale", "meta")
        event_key = self.key("whale", "events")
        btc_key = self.key("whale", "btc")

        def _op() -> dict[str, Any]:
            meta = self.client.hgetall(meta_key)
            last_sync = _float(meta.get("last_sync"), 0.0)
            is_connected = str(meta.get("is_connected", "0")) == "1"
            raw_events = self.client.lrange(event_key, 0, self.max_events - 1)
            events = [item for item in (_json_or_none(raw) for raw in raw_events) if isinstance(item, dict)]
            btc_prices = [_float(value, 0.0) for value in self.client.lrange(btc_key, 0, -1)]
            btc_move = 0.0
            if len(btc_prices) >= 2 and btc_prices[0] != 0:
                btc_move = ((btc_prices[-1] - btc_prices[0]) / btc_prices[0]) * 100
            return {
                "live": (now - last_sync) < 10 and is_connected,
                "backend": self.backend_name,
                "last_sync": last_sync,
                "btc_move": round(btc_move, 4),
                "events": events,
                "last_error": meta.get("last_error") or self._last_error,
            }

        return self._safe("whale.status", _empty_whale_status(self.backend_name, self._last_error), _op)


def _radar_signal_payload(
    sym_clean: str,
    price: float,
    chg_main: float,
    chg_ref: float,
    volume: float,
    signal_type: str,
    mode: str,
    snap_p: int,
    snap_d: int,
) -> dict[str, Any]:
    return {
        "time": datetime.now().strftime("%H:%M:%S"),
        "symbol": sym_clean,
        "price": f"{price:.4f}" if price < 1 else f"{price:.2f}",
        "chg": round(chg_main, 4),
        "ref": round(chg_ref, 4),
        "vol": round(volume, 2),
        "type": signal_type,
        "mode": mode,
        "snap_p": snap_p,
        "snap_d": snap_d,
    }


def _whale_event_payload(symbol: str, volume_usdt: float, impact: float, type_label: str, now: float, hits: int) -> dict[str, Any]:
    raw_side = "BUY" if impact > 0 else "SELL"
    return {
        "time": datetime.now().strftime("%H:%M:%S"),
        "symbol": symbol.upper().replace("USDT", ""),
        "hits": hits,
        "side": raw_side,
        "raw_side": raw_side,
        "impact": round(impact, 4),
        "vol_usdt": round(volume_usdt, 2),
        "event_type": type_label,
        "ts_start": now,
        "ts_last": now,
    }


def _parse_radar_top(raw_stats: dict[str, str]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, int]] = {}
    for field, value in raw_stats.items():
        try:
            symbol, side = field.split(":", 1)
            if side not in {"PUMP", "DUMP"}:
                continue
            grouped.setdefault(symbol, {"PUMP": 0, "DUMP": 0})[side] += int(value)
        except (ValueError, TypeError):
            continue
    top = sorted(grouped.items(), key=lambda item: item[1].get("PUMP", 0) + item[1].get("DUMP", 0), reverse=True)[:5]
    return [{"symbol": sym, "pump": cnt.get("PUMP", 0), "dump": cnt.get("DUMP", 0)} for sym, cnt in top]


def _json_or_none(raw: Any) -> Any:
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def _float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_redis_url(url: str) -> str:
    # Avoid exposing credentials in /health.
    if "@" not in url:
        return url
    scheme, rest = url.split("://", 1) if "://" in url else ("redis", url)
    return f"{scheme}://***@{rest.split('@', 1)[1]}"


def _empty_radar_status(backend: str, error: str | None) -> dict[str, Any]:
    return {
        "live": False,
        "backend": backend,
        "last_heartbeat": 0.0,
        "total_pairs": 0,
        "signals": [],
        "top_activity": [],
        "last_error": error,
    }


def _empty_whale_status(backend: str, error: str | None) -> dict[str, Any]:
    return {
        "live": False,
        "backend": backend,
        "last_sync": 0.0,
        "btc_move": 0.0,
        "events": [],
        "last_error": error,
    }


def create_stores() -> tuple[RadarStoreProtocol, WhaleStoreProtocol]:
    if store_settings.backend == "redis":
        logger.info("Using Redis store backend: %s", _safe_redis_url(store_settings.redis_url))
        return (
            RedisRadarStore(
                prefix=store_settings.redis_prefix,
                url=store_settings.redis_url,
                socket_timeout=store_settings.redis_socket_timeout,
                max_signals=radar_settings.max_display_rows,
                max_history=radar_settings.max_history,
            ),
            RedisWhaleStore(
                prefix=store_settings.redis_prefix,
                url=store_settings.redis_url,
                socket_timeout=store_settings.redis_socket_timeout,
                max_events=whale_settings.max_rows,
                max_buffer_age=whale_settings.market_buffer_max_age,
            ),
        )
    logger.info("Using in-memory store backend")
    return RadarStore(max_signals=radar_settings.max_display_rows, max_history=radar_settings.max_history), WhaleStore(max_events=whale_settings.max_rows)


radar_store, whale_store = create_stores()
