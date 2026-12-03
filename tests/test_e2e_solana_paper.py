from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect
import json
from pathlib import Path

import pytest

import markets.risk.engine as real_m6_engine
from markets.paper.m6_bridge import M6PaperBridge, RiskGateViolation
from markets.paper.sqlite_ledger import LedgerError, SqlitePaperLedger
from markets.providers.solana_dex_feed import CandleBar, PoolMarketSnapshot
import runner
from markets.strategies.engine import evaluate_report
from markets.strategies.meme_momentum_s1 import SolanaMemeMomentumS1
from runner import build_strategy_report, validate_closed_candles

LISTING = "crypto:raydium-spot:WIF-SOL"
POOL = "EP2ib6dYdEeqD8MfE2ezHCxX3kP3K2eLKkirfPm5eyMx"


def _risk_limits():
    return {
        "version":"solana-meme-paper-m6-v1",
        "allowed_asset_classes":["crypto"], "allowed_listings":[LISTING],
        "max_risk_fraction_per_trade":"0.01", "max_position_notional":"100",
        "max_exposure_fraction":"0.25", "quantity_step":"0.01",
        "money_quantum":"0.01", "max_price_age_s":600, "pyramiding":False,
    }


def _bars(closed_at):
    result, price = [], 1.0
    for i in range(30):
        open_time = closed_at - timedelta(seconds=300 * (30 - i))
        price *= 1.0005 if i < 22 else 1.004
        volume = 50000.0 if i == 29 else 15000.0
        result.append(CandleBar(open_time, price*0.998, price*1.002, price*0.997, price, volume))
    return result


def _decision(ledger, bars, now):
    clean = validate_closed_candles(bars, now_utc=now, max_age_seconds=600)
    parsed, report = build_strategy_report(
        listing=LISTING, bars=clean, now_s=int(now.timestamp()), venue="raydium"
    )
    position = ledger.get_positions().get(LISTING)
    settings = {
        "current_position_qty":0.0 if position is None else position.quantity,
        "avg_entry_price":0.0 if position is None else position.avg_entry_price,
        "available_cash_usd":ledger.get_cash_usd(),
        "allocation_fraction":0.05, "stop_loss_pct":0.08, "take_profit_pct":0.18,
    }
    return evaluate_report(SolanaMemeMomentumS1(), parsed, report, settings), clean


def _execute(ledger, decision, bars, now, bridge=None):
    bridge = bridge or M6PaperBridge(ledger, risk_budget_usd="10", fee_bps="25", base_slippage_bps="15")
    last = bars[-1]
    return bridge.evaluate_and_execute(
        strategy_decision=decision, now_s=int(now.timestamp()),
        price_as_of_s=int(last.timestamp_utc.timestamp())+300,
        mark_prices={LISTING:str(last.close)}, pool_address=POOL,
        pool_liquidity_usd="500000", risk_limits=_risk_limits(),
        data_source="synthetic-fixture-for-offline-test",
    )


def test_m6_evaluator_is_real_not_mocked():
    assert inspect.isfunction(real_m6_engine.evaluate_risk)
    assert real_m6_engine.evaluate_risk.__module__ == "markets.risk.engine"


def test_buy_duplicate_restart_sell_and_equity_reconciliation(tmp_path):
    db = str(tmp_path / "tmm_e2e.db")
    now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
    ledger = SqlitePaperLedger(db, "1000")
    bridge = M6PaperBridge(ledger, risk_budget_usd="10", fee_bps="25", base_slippage_bps="15")
    try:
        bars = _bars(now)
        decision, clean = _decision(ledger, bars, now)
        assert decision.decision == "BUY"
        buy = _execute(ledger, decision, clean, now, bridge)
        assert buy.risk_decision.status == "ELIGIBLE"
        assert buy.receipt is not None
        assert float(buy.receipt.fee_usd) > 0
        assert float(buy.receipt.slippage_usd) > 0
        assert buy.receipt.approved_quantity == buy.risk_decision.approved_quantity
        with pytest.raises(RiskGateViolation, match="Duplicate PAPER proposal"):
            _execute(ledger, decision, clean, now, bridge)

        cash_after_buy = ledger.get_cash_usd()
        position_before = ledger.get_positions()[LISTING]
        equity_before = ledger.compute_total_equity_usd({LISTING:clean[-1].close})
        ledger.close()

        restarted = SqlitePaperLedger(db, "1000")
        try:
            assert restarted.get_cash_usd() == pytest.approx(cash_after_buy)
            restored = restarted.get_positions()[LISTING]
            assert restored.quantity == pytest.approx(position_before.quantity)
            assert ledger_closed_equity(restored, restarted, clean[-1].close) == pytest.approx(equity_before)
            assert buy.proposal_id in restarted.get_seen_proposal_ids()

            exit_now = now + timedelta(seconds=300)
            last = clean[-1]
            raised_close = last.close * 1.22
            pump = CandleBar(now, last.close, raised_close*1.002, last.close*0.998, raised_close, 60000.0)
            sell_decision, exit_bars = _decision(restarted, clean+[pump], exit_now)
            assert sell_decision.decision == "SELL"
            sell = _execute(
                restarted, sell_decision, exit_bars, exit_now,
                M6PaperBridge(restarted, risk_budget_usd="10", fee_bps="25", base_slippage_bps="15"),
            )
            assert sell.risk_decision.status == "ELIGIBLE"
            assert sell.receipt is not None
            assert LISTING not in restarted.get_positions()
            assert restarted.get_cash_usd() > cash_after_buy
            assert restarted.compute_total_equity_usd({}) == pytest.approx(restarted.get_cash_usd())
            assert len(restarted.get_trades()) == 2
        finally:
            restarted.close()
    finally:
        try:
            ledger.close()
        except Exception:
            pass


def ledger_closed_equity(position, ledger, mark):
    return ledger.compute_total_equity_usd({LISTING:mark})


def test_quiet_candle_gaps_allowed_but_non_increasing_order_refused():
    now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
    bars = _bars(now)
    with_gap = bars[:12] + bars[13:]
    assert len(validate_closed_candles(with_gap, now_utc=now, max_age_seconds=600)) >= 24
    bad = list(with_gap)
    bad[3], bad[4] = bad[4], bad[3]
    with pytest.raises(Exception, match="strictly increasing"):
        validate_closed_candles(bad, now_utc=now, max_age_seconds=600)


def test_stale_latest_candle_fails_closed():
    now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
    stale = _bars(now - timedelta(minutes=25))
    with pytest.raises(Exception, match="stale or future-dated"):
        validate_closed_candles(stale, now_utc=now, max_age_seconds=600)


def test_ledger_rejects_fill_without_m6_eligible_decision(tmp_path):
    ledger = SqlitePaperLedger(str(tmp_path / "gate.db"), "1000")
    try:
        with pytest.raises(LedgerError, match="real M6 ELIGIBLE"):
            ledger.record_fill(
                proposal_id="bypass", canonical_symbol=LISTING, pool_address=POOL,
                side="BUY", requested_qty="1", approved_qty="1",
                fill_price_usd="1", fee_usd="0.01", slippage_usd="0.001",
            )
        assert ledger.get_cash_usd() == pytest.approx(1000)
        assert ledger.get_trades() == []
    finally:
        ledger.close()


def test_live_runner_reports_successful_no_trade_below_market_thresholds(monkeypatch, tmp_path, capsys):
    now = datetime.now(timezone.utc)
    aligned_close = datetime.fromtimestamp((int(now.timestamp()) // 300) * 300, tz=timezone.utc)
    bars = _bars(aligned_close)
    snapshot = PoolMarketSnapshot(
        canonical_symbol="WIF-SOL",
        pool_address=POOL,
        mark_price_usd=bars[-1].close,
        liquidity_usd=3956429.52,
        volume_24h_usd=208585.80,
        observed_at_utc=now,
        base_token_address="EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
        quote_token_address="So11111111111111111111111111111111111111112",
        dex="raydium",
        eligibility_reasons=("MIN_VOLUME_24H_USD",),
    )

    class FeedFixture:
        def fetch_pool_metrics(self, *args, **kwargs):
            return snapshot

        def fetch_pool_metrics_batch(self, pools):
            return {pool["pool_address"]:snapshot for pool in pools}

        def fetch_5m_candles(self, *args, **kwargs):
            return bars

        def close(self):
            pass

    monkeypatch.setattr(runner, "SolanaDexFeed", FeedFixture)
    db = str(tmp_path / "no_trade.db")
    status_path = str(tmp_path / "paper_status.json")
    config = json.loads(Path("config/solana_approved_pools.json").read_text(encoding="utf-8"))
    config["pools"] = [p for p in config["pools"] if p["m6_listing"] == LISTING]
    config_path = tmp_path / "wif_no_trade_config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    result = runner.run_paper_once(str(config_path), db, status_path)

    assert result == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["status"] == "NO_TRADE"
    assert output["reason_codes"] == ["MIN_VOLUME_24H_USD"]
    assert output["paper_execution"] == "NOT_ATTEMPTED"
    assert output["required_minimums_usd"]["volume_24h"] == 500000.0

    status = json.loads((tmp_path / "paper_status.json").read_text(encoding="utf-8"))
    assert status["mode"] == "PAPER"
    assert status["live_trading_enabled"] is False
    assert status["run_status"] == "NO_ELIGIBLE_POOLS"
    assert status["cash_usd"] == pytest.approx(1000.0)
    assert status["total_equity_usd"] == pytest.approx(1000.0)
    assert status["win_rate"] is None
    assert status["profit_factor"] is None
    assert status["equity_multiplier"] == pytest.approx(1.0)
    assert status["max_drawdown_pct"] == pytest.approx(0.0)
    assert 1.35 <= status["adaptive_weights"]["volume_surge_threshold"] <= 2.25
    assert status["adaptive_weights"]["posterior_win_probability"] == pytest.approx(0.5)
    assert status["open_positions"] == []
    assert status["recent_m6_decisions"] == []
    assert status["executed_fills"] == []
    assert status["pool_evaluations"][0]["reason_codes"] == ["MIN_VOLUME_24H_USD"]

    ledger = SqlitePaperLedger(db, "1000")
    try:
        assert ledger.get_trades() == []
        assert ledger.get_cash_usd() == pytest.approx(1000.0)
    finally:
        ledger.close()
