from __future__ import annotations

from app.core.config import RadarSettings
from app.core.store import RadarStore
from app.engines.radar import RadarEngine


def build_engine() -> tuple[RadarEngine, RadarStore]:
    store = RadarStore(max_signals=10, max_history=1200)
    settings = RadarSettings(
        fast_strike_chg=1.5,
        fast_strike_min_vol_1m=1000,
        min_vol_3m=1000,
        min_chg_3m=1.0,
        confirm_chg_15m=2.5,
        long_window=900,
        signal_cooldown_seconds=0,
    )
    return RadarEngine(store, settings), store


def test_flash_pump_candidate_is_created() -> None:
    engine, store = build_engine()
    base_ts = 1_000_000.0
    for idx in range(20):
        store.add_tick("ABCUSDT", base_ts + idx * 3, 100.0, 1000.0 + idx * 100)
    now = base_ts + 61
    store.add_tick("ABCUSDT", now, 102.0, 4000.0)

    candidate = engine.evaluate_symbol("ABCUSDT", now)

    assert candidate is not None
    assert candidate.signal_type == "PUMP"
    assert candidate.mode == "FLASH"


def test_signal_cooldown_blocks_duplicate() -> None:
    store = RadarStore(max_signals=10, max_history=1200)
    added = store.add_signal(
        symbol="ABCUSDT",
        price=1.0,
        chg_main=2.0,
        chg_ref=0.0,
        volume=50000,
        signal_type="PUMP",
        mode="FLASH",
        cooldown_seconds=30,
    )
    duplicate = store.add_signal(
        symbol="ABCUSDT",
        price=1.0,
        chg_main=2.0,
        chg_ref=0.0,
        volume=50000,
        signal_type="PUMP",
        mode="FLASH",
        cooldown_seconds=30,
    )

    assert added is True
    assert duplicate is False
    assert len(store.status()["signals"]) == 1
