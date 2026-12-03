from __future__ import annotations

from markets.providers.solana_dex_feed import SolanaDexFeed
from markets.strategies.meme_momentum_s1 import evaluate_meme_momentum


def test_choppy_market_is_skipped():
    closes = [1.0 + (0.0001 if i % 2 else 0.0) for i in range(30)]
    volumes = [10000.0] * 29 + [30000.0]
    result = evaluate_meme_momentum(
        closes=closes, volumes_usd=volumes, current_position_qty=0.0,
        avg_entry_price=0.0, available_cash_usd=1000.0,
    )
    assert result.action == "HOLD"
    assert result.indicators["choppy_regime"] == 1.0


def test_confirmed_trend_and_volume_surge_can_signal_buy():
    closes = [1.0]
    for _ in range(29):
        closes.append(closes[-1] * 1.003)
    volumes = [15000.0] * 29 + [50000.0]
    result = evaluate_meme_momentum(
        closes=closes, volumes_usd=volumes, current_position_qty=0.0,
        avg_entry_price=0.0, available_cash_usd=1000.0,
    )
    assert result.action == "BUY"
    assert result.stop_price_usd is not None
    assert result.stop_price_usd < result.mark_price_usd
    assert result.indicators["trend_confirmed"] == 1.0


def test_gecko_rate_constants_stay_below_public_rate_ceiling():
    import markets.providers.solana_dex_feed as feed_module
    assert feed_module.GECKOTERMINAL_MIN_INTERVAL_SECONDS >= 2.0
    assert feed_module.GECKOTERMINAL_MAX_RETRIES == 3
    assert SolanaDexFeed.__doc__ is not None
