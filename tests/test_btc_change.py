from app.services.btc_change import BtcChangeService


def _kline(close: float, close_time: int = 1234567890):
    return [0, "0", "0", "0", str(close), "0", close_time, "0", 0, "0", "0", "0"]


def test_btc_change_parse_klines():
    # LIMIT=17: indices 0-16, payload[-1]=açık mum (atılır), payload[-2]=son kapanan
    payload = [_kline(100 + i, i) for i in range(17)]
    # closes: 100..116
    # current  = payload[-2]  = payload[15] = 115
    # ref_5m   = payload[-7]  = payload[10] = 110
    # ref_15m  = payload[-17] = payload[0]  = 100
    result = BtcChangeService()._parse_klines(payload)

    assert result["ok"] is True
    assert result["symbol"] == "BTCUSDT"
    assert result["price"] == 115.0
    assert round(result["change_5m"], 4) == round(((115 - 110) / 110) * 100, 4)
    assert round(result["change_15m"], 4) == round(((115 - 100) / 100) * 100, 4)


def test_btc_change_rejects_short_payload():
    result = BtcChangeService()._parse_klines([_kline(100)])

    assert result["ok"] is False
    assert result["change_5m"] is None
    assert result["change_15m"] is None
