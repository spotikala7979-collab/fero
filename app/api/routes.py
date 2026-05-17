from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import app_settings, radar_settings, store_settings, whale_settings
from app.core.store import radar_store, whale_store
from app.services.btc_change import btc_change_service
from app.services.liquidation_service import bridge_store, liquidation_service

router = APIRouter()


@router.get("/api/radar")
def get_radar():
    return radar_store.status()


@router.get("/api/whale")
def get_whale():
    return whale_store.status()


@router.get("/api/btc-change")
def get_btc_change():
    return btc_change_service.get_status()


@router.get("/api/liquidations")
def get_liquidations():
    return liquidation_service.get_status()


@router.post("/coinglass-liquidations")
async def coinglass_bridge(request: Request):
    """CoinGlass Chrome extension → bu endpoint'e POST atar."""
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid json"}, status_code=400)
    bridge_store.update(payload)
    return {"ok": True, "source": payload.get("source", "?"), "method": payload.get("method", "?")}


@router.get("/api/config")
def get_public_config():
    return {
        "app_name": app_settings.app_name,
        "store": {"backend": store_settings.backend},
        "radar": {
            "tri_window": radar_settings.tri_window,
            "long_window": radar_settings.long_window,
            "fast_strike_chg": radar_settings.fast_strike_chg,
            "min_chg_3m": radar_settings.min_chg_3m,
            "poll_seconds": radar_settings.poll_seconds,
        },
    }


@router.get("/health")
def health():
    liq = liquidation_service.get_status()
    return {
        "ok": True,
        "liq_source": liq.get("source"),
        "liq_live":   liq.get("live"),
        "liq_total":  liq.get("total_1h"),
    }
