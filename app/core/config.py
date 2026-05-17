"""Application configuration.

The v3 architecture supports two deployment modes:

1. Single-process MVP mode for a Windows VPS or local testing.
2. Multi-process production mode where API and collectors share state through Redis.

All operational values can be controlled with environment variables so the same
codebase can be used in both modes without edits.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Callable, Literal, TypeVar

from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")


def _get_env(name: str, default: T, cast: Callable[[str], T]) -> T:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return cast(raw)
    except Exception:
        return default


def _get_bool(name: str, default: bool) -> bool:
    return _get_env(name, default, lambda value: value.strip().lower() in {"1", "true", "yes", "on"})


def _get_float(name: str, default: float) -> float:
    return _get_env(name, default, float)


def _get_int(name: str, default: int) -> int:
    return _get_env(name, default, int)


def _get_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if not raw:
        return default
    return [item.strip().lower() for item in raw.split(",") if item.strip()]


class AppSettings(BaseModel):
    app_name: str = Field(default_factory=lambda: os.getenv("APP_NAME", "Fero Radar"))
    debug: bool = Field(default_factory=lambda: _get_bool("APP_DEBUG", False))
    cors_origins: list[str] = Field(default_factory=lambda: _get_list("CORS_ORIGINS", ["*"]))
    # v3 default: API process does not own collectors. run.bat can override this
    # for easy local/single-process use.
    enable_collectors: bool = Field(default_factory=lambda: _get_bool("ENABLE_COLLECTORS", False))
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())


class StoreSettings(BaseModel):
    backend: Literal["memory", "redis"] = Field(
        default_factory=lambda: os.getenv("STORE_BACKEND", "memory").strip().lower() or "memory"
    )
    redis_url: str = Field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    redis_prefix: str = Field(default_factory=lambda: os.getenv("REDIS_PREFIX", "karaca:pump"))
    redis_socket_timeout: float = Field(default_factory=lambda: _get_float("REDIS_SOCKET_TIMEOUT", 2.0))

    @field_validator("redis_prefix")
    @classmethod
    def normalize_prefix(cls, value: str) -> str:
        clean = value.strip().strip(":")
        return clean or "karaca:pump"


class RadarSettings(BaseModel):
    min_vol_3m: float = Field(default_factory=lambda: _get_float("RADAR_MIN_VOL_3M", 100000))
    min_chg_3m: float = Field(default_factory=lambda: _get_float("RADAR_MIN_CHG_3M", 1.1))
    confirm_chg_15m: float = Field(default_factory=lambda: _get_float("RADAR_CONFIRM_CHG_15M", 2.5))
    fast_strike_chg: float = Field(default_factory=lambda: _get_float("RADAR_FAST_STRIKE_CHG", 1.5))
    fast_strike_min_vol_1m: float = Field(default_factory=lambda: _get_float("RADAR_FAST_STRIKE_MIN_VOL_1M", 50000))
    tri_window: int = Field(default_factory=lambda: _get_int("RADAR_TRI_WINDOW", 180))
    long_window: int = Field(default_factory=lambda: _get_int("RADAR_LONG_WINDOW", 900))
    max_display_rows: int = Field(default_factory=lambda: _get_int("RADAR_MAX_DISPLAY_ROWS", 100))
    signal_cooldown_seconds: int = Field(default_factory=lambda: _get_int("RADAR_SIGNAL_COOLDOWN_SECONDS", 20))
    poll_seconds: float = Field(default_factory=lambda: _get_float("RADAR_POLL_SECONDS", 1.0))
    max_history: int = Field(default_factory=lambda: _get_int("RADAR_MAX_HISTORY", 1200))


class WhaleSettings(BaseModel):
    min_impact: float = Field(default_factory=lambda: _get_float("WHALE_MIN_IMPACT", 0.20))
    min_vol_limit: float = Field(default_factory=lambda: _get_float("WHALE_MIN_VOL_LIMIT", 25000))
    lookback_window: float = Field(default_factory=lambda: _get_float("WHALE_LOOKBACK_WINDOW", 3.0))
    streak_window: int = Field(default_factory=lambda: _get_int("WHALE_STREAK_WINDOW", 10))
    max_rows: int = Field(default_factory=lambda: _get_int("WHALE_MAX_ROWS", 50))
    reconnect_seconds: float = Field(default_factory=lambda: _get_float("WHALE_RECONNECT_SECONDS", 5.0))
    market_buffer_max_age: int = Field(default_factory=lambda: _get_int("WHALE_MARKET_BUFFER_MAX_AGE", 30))
    symbols: list[str] = Field(
        default_factory=lambda: _get_list(
            "WHALE_SYMBOLS",
            [
                "espusdt", "banusdt", "iousdt", "bluaiusdt", "alchusdt", "stousdt",
                "treeusdt", "beatusdt", "btcusdt", "ethusdt", "solusdt", "nightusdt",
                "adausdt", "dogeusdt", "atusdt", "fetusdt", "injusdt", "musdt",
                "flowusdt", "partiusdt", "tradoorusdt", "avaxusdt",
            ],
        )
    )

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, symbols: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for symbol in symbols:
            clean = symbol.strip().lower()
            if not clean:
                continue
            if not clean.endswith("usdt"):
                clean = f"{clean}usdt"
            if clean not in seen:
                normalized.append(clean)
                seen.add(clean)
        return normalized


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    return AppSettings()


@lru_cache(maxsize=1)
def get_store_settings() -> StoreSettings:
    return StoreSettings()


@lru_cache(maxsize=1)
def get_radar_settings() -> RadarSettings:
    return RadarSettings()


@lru_cache(maxsize=1)
def get_whale_settings() -> WhaleSettings:
    return WhaleSettings()


app_settings = get_app_settings()
store_settings = get_store_settings()
radar_settings = get_radar_settings()
whale_settings = get_whale_settings()
