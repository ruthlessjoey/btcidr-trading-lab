from __future__ import annotations

import json
import math
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

from markets.learning.adaptive_scorer import AdaptiveScorer
from markets.paper.m6_bridge import M6PaperBridge
from markets.paper.sqlite_ledger import SqlitePaperLedger
from markets.providers.solana_dex_feed import CandleBar, SolanaDexFeed
from markets.strategies.engine import evaluate_report
from markets.strategies.meme_momentum_s1 import SolanaMemeMomentumS1
from runner import build_strategy_report, compute_performance_metrics

LISTING = "crypto:orca-spot:PUMP-SOL"
POOL = "BofA2ViUSudPBTUms2KRuG6AHNeMawjNfwqTJDgx5BKW"
BASE_MINT = "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn"
QUOTE_MINT = "So11111111111111111111111111111111111111112"


def deterministic_pump_fixture() -> list[CandleBar]:
    """Synthetic deterministic multi-day fixture; not represented as real market history."""
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    bars, price = [], 0.0025
    for i in range(576):
        phase = i % 80
        previous_price = price
        if i == 29:
            price *= 0.90  # deterministic adverse shock to exercise the stop-loss path
        elif phase < 55:
            price *= 1.004
        else:
            price *= 0.994
        open_price = previous_price
        high = max(open_price, price) * 1.002
        low = min(open_price, price) * 0.998
        volume = 50000.0 if phase < 55 and i % 7 == 0 else 15000.0
        bars.append(CandleBar(start + timedelta(seconds=300*i),open_price,high,low,price,volume))
    return bars


def _risk_limits():
    return {
        "version":"solana-meme-paper-m6-v1","allowed_asset_classes":["crypto"],
        "allowed_listings":[LISTING],"max_risk_fraction_per_trade":"0.01",
        "max_position_notional":"100","max_exposure_fraction":"0.25",
        "quantity_step":"0.000001","money_quantum":"0.01",
        "max_price_age_s":900,"pyramiding":False,
    }


def _live_market_data():
    feed = SolanaDexFeed()
    try:
        snapshot = feed.fetch_pool_metrics(
            LISTING, POOL, 250000.0, 500000.0,
            expected_dex="orca", expected_base_mint=BASE_MINT,
            expected_quote_mint=QUOTE_MINT,
        )
        bars = feed.fetch_5m_candles(
            POOL, base_token_address=BASE_MINT,
            limit=1000, max_age_seconds=900,
        )
        if snapshot.eligibility_reasons:
            raise AssertionError(
                "Live DEX Screener snapshot failed M6 eligibility: "
                + ",".join(snapshot.eligibility_reasons)
            )
        latest_gecko_close = bars[-1].close
        price_divergence_fraction = abs(
            snapshot.mark_price_usd - latest_gecko_close
        ) / snapshot.mark_price_usd
        if price_divergence_fraction > 0.05:
            raise AssertionError(
                "Live DEX Screener/GeckoTerminal price divergence exceeds 5%"
            )
        return bars, {
            "liquidity_usd": snapshot.liquidity_usd,
            "volume_24h_usd": snapshot.volume_24h_usd,
            "mark_price_usd": snapshot.mark_price_usd,
            "gecko_latest_close_usd": latest_gecko_close,
            "price_divergence_fraction": price_divergence_fraction,
            "price_divergence_pct": price_divergence_fraction * 100.0,
            "snapshot_observed_at_utc": snapshot.observed_at_utc.isoformat(),
            "market_envelope_source":
                "live_dexscreener_snapshot_applied_across_gecko_5m_window",
        }
    finally:
        feed.close()


def replay_pump(bars, db_path, market_envelope=None):
    if len(bars) < 100:
        raise AssertionError("Replay requires at least 100 completed 5m candles")
    if market_envelope is None:
        # Synthetic fixture envelope is explicitly not live market evidence.
        liquidity_usd, volume_24h_usd = 2200000.0, 2300000.0
        divergence = 0.0
        envelope_source = "synthetic_fixture_not_live_market_evidence"
        price_divergence_pct = 0.0
    else:
        liquidity_usd = float(market_envelope["liquidity_usd"])
        volume_24h_usd = float(market_envelope["volume_24h_usd"])
        divergence = float(market_envelope["price_divergence_fraction"])
        price_divergence_pct = float(market_envelope["price_divergence_pct"])
        envelope_source = market_envelope["market_envelope_source"]
    if liquidity_usd < 250000:
        raise AssertionError("Market envelope failed $250,000 minimum liquidity")
    if volume_24h_usd < 500000:
        raise AssertionError("Market envelope failed $500,000 minimum 24h volume")
    if not math.isfinite(divergence) or divergence > 0.05:
        raise AssertionError("Market envelope failed 5% maximum price divergence")
    ledger = SqlitePaperLedger(str(db_path),"1000")
    bridge = M6PaperBridge(ledger,risk_budget_usd="10",fee_bps="25",
                            base_slippage_bps="5",max_slippage_bps="250")
    scorer = AdaptiveScorer(ledger)
    strategy = SolanaMemeMomentumS1()
    m6_decisions = 0
    equity_peak = 1000.0
    max_mark_to_market_drawdown = 0.0
    try:
        for index in range(24,len(bars)+1):
            window = bars[max(0,index-60):index]
            latest = window[-1]
            now_s = int((latest.timestamp_utc + timedelta(seconds=300)).timestamp())
            parsed, report = build_strategy_report(listing=LISTING,bars=window,
                                                   now_s=now_s,venue="orca")
            closes=[bar.close for bar in window]
            ranges=[max(window[j].high-window[j].low,
                         abs(window[j].high-closes[j-1]),
                         abs(window[j].low-closes[j-1]))/closes[j]
                    for j in range(1,len(closes))]
            atr=sum(ranges[-14:])/min(14,len(ranges))
            baseline=sum(bar.volume_usd for bar in window[-11:-1])/10
            vol_ratio=latest.volume_usd/baseline if baseline>0 else 0.0
            context=AdaptiveScorer.context(volume_ratio=vol_ratio,atr_fraction=atr,
                                           divergence_fraction=divergence,
                                           utc_hour=latest.timestamp_utc.hour)
            learned = scorer.thresholds(context)
            position = ledger.get_positions().get(LISTING)
            settings = {
                "current_position_qty":0.0 if position is None else position.quantity,
                "avg_entry_price":0.0 if position is None else position.avg_entry_price,
                "available_cash_usd":ledger.get_cash_usd(),
                "allocation_fraction":0.05,
                "stop_loss_pct":0.08,"take_profit_pct":0.18,
                "volume_surge_threshold":learned["volume_surge_threshold"],
            }
            decision = evaluate_report(strategy,parsed,report,settings)
            result=bridge.evaluate_and_execute(
                strategy_decision=decision,now_s=now_s,price_as_of_s=now_s,
                mark_prices={LISTING:str(latest.close)},pool_address=POOL,
                pool_liquidity_usd=liquidity_usd,risk_limits=_risk_limits(),
                data_source=(
                    "live-dexscreener-geckoterminal-replay"
                    if market_envelope is not None
                    else "deterministic-synthetic-replay"
                ),learning_context=context,
            )
            m6_decisions += 1
            equity = ledger.compute_total_equity_usd({LISTING:str(latest.close)})
            equity_peak = max(equity_peak,equity)
            if equity_peak > 0:
                max_mark_to_market_drawdown = max(max_mark_to_market_drawdown,(equity_peak-equity)/equity_peak)
        if LISTING in ledger.get_positions():
            # No fabricated terminal mark-to-market close: open exposure is excluded from round-trip stats.
            pass
        metrics=compute_performance_metrics(ledger)
        metrics["m6_decisions"]=m6_decisions
        metrics["max_drawdown_pct"]=max_mark_to_market_drawdown
        metrics["max_drawdown_basis"]="mark_to_market_each_completed_5m_candle"
        metrics["mark_to_market_net_return_pct"]=(equity-1000.0)/1000.0
        metrics["paper_fills"]=len(ledger.get_trades())
        metrics["trade_count"]=metrics["closed_round_trips"]
        metrics["cost_model"]={"fee_bps_per_side":25,"base_slippage_bps":5,
                               "approx_total_cost_pct_per_side":0.30}
        metrics["fixture"]=(
            "live_geckoterminal_pump_5m_history"
            if market_envelope is not None
            else "deterministic_synthetic_pump_5m_not_real_market_history"
        )
        metrics["market_envelope_source"]=envelope_source
        metrics["liquidity_usd"]=liquidity_usd
        metrics["volume_24h_usd"]=volume_24h_usd
        metrics["price_divergence_pct"]=price_divergence_pct
        if market_envelope is not None:
            metrics["market_snapshot_mark_price_usd"]=market_envelope["mark_price_usd"]
            metrics["gecko_latest_close_usd"]=market_envelope["gecko_latest_close_usd"]
            metrics["market_snapshot_observed_at_utc"]=market_envelope["snapshot_observed_at_utc"]
        metrics["adaptive_weights"]=scorer.thresholds()
        return metrics
    finally:
        ledger.close()


def test_historical_pump_replay_uses_real_m6_and_sqlite(tmp_path):
    market_envelope = None
    if os.getenv("TMM_REPLAY_LIVE_GECKO") == "1":
        bars, market_envelope = _live_market_data()
    else:
        bars = deterministic_pump_fixture()
    db_path = Path(os.getenv("TMM_REPLAY_DB_PATH", str(tmp_path/"pump_replay.db")))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    metrics = replay_pump(bars, db_path, market_envelope=market_envelope)
    assert metrics["m6_decisions"] > 0
    assert metrics["paper_fills"] >= 0
    assert 0.5 <= metrics["equity_multiplier"] < 10
    assert 0.0 <= metrics["max_drawdown_pct"] < 1.0
    assert metrics["trade_count"] > 0
    assert metrics["profit_factor_status"] == "FINITE"
    assert metrics["adaptive_weights"]["wins"] + metrics["adaptive_weights"]["losses"] == metrics["trade_count"]
    print("PUMP_REPLAY_METRICS="+json.dumps(metrics,sort_keys=True))
