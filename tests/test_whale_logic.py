from __future__ import annotations

from app.core.config import WhaleSettings
from app.core.store import WhaleStore
from app.engines.whale import WhaleEngine


def test_whale_sweep_event_is_created() -> None:
    store = WhaleStore(max_events=10)
    settings = WhaleSettings(min_impact=0.2, min_vol_limit=100, lookback_window=3, streak_window=10, symbols=["btcusdt"])
    engine = WhaleEngine(store, settings)
    now = 1_000_000.0
    store.add_trade("ABC", 100.0, 60.0, now)
    store.add_trade("ABC", 100.5, 70.0, now + 1)

    engine.check_signals("ABC", now + 1)

    events = store.status()["events"]
    assert len(events) == 1
    assert events[0]["symbol"] == "ABC"
    assert events[0]["side"] == "BUY"


def test_whale_streak_merges_events() -> None:
    store = WhaleStore(max_events=10)
    now = 1_000_000.0
    store.upsert_event(symbol="ABC", volume_usdt=1000, impact=0.3, type_label="SWEEP", streak_window=10, now=now)
    store.upsert_event(symbol="ABC", volume_usdt=2000, impact=0.4, type_label="SWEEP", streak_window=10, now=now + 2)

    events = store.status()["events"]
    assert len(events) == 1
    assert events[0]["hits"] == 2
    assert events[0]["vol_usdt"] == 2000
