"""One-cycle Solana meme-coin PAPER runner. No LIVE execution path exists."""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from markets.candles import Candle
from markets.identity import parse_listing
from markets.paper.m6_bridge import M6PaperBridge
from markets.paper.sqlite_ledger import SqlitePaperLedger
from markets.learning.adaptive_scorer import AdaptiveScorer
from markets.providers.solana_dex_feed import CandleBar, SolanaDexFeed, StaleCandleDataError
from markets.strategies.engine import evaluate_report
from markets.strategies.meme_momentum_s1 import SolanaMemeMomentumS1

CANDLE_SECONDS = 300
MIN_HISTORY = 24


class PaperRunnerError(RuntimeError):
    """The PAPER cycle cannot safely proceed."""


def validate_closed_candles(bars, *, now_utc: datetime, max_age_seconds: int) -> list[CandleBar]:
    if now_utc.tzinfo is None or now_utc.utcoffset() is None:
        raise PaperRunnerError("Evaluation time must be timezone-aware")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 0:
        raise PaperRunnerError("max_age_seconds must be a nonnegative integer")
    now = now_utc.astimezone(timezone.utc)
    clean = []
    previous = None
    for index, bar in enumerate(bars):
        stamp = bar.timestamp_utc
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise PaperRunnerError(f"Candle {index} timestamp is naive")
        stamp = stamp.astimezone(timezone.utc)
        open_s = int(stamp.timestamp())
        if stamp.microsecond or open_s < 0 or open_s % CANDLE_SECONDS:
            raise PaperRunnerError("Candle timestamp is not aligned to a five-minute boundary")
        if previous is not None and open_s <= previous:
            raise PaperRunnerError("Candle timestamps must be strictly increasing")
        previous = open_s
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume_usd)
        if not all(math.isfinite(float(v)) for v in values):
            raise PaperRunnerError("Candle contains non-finite values")
        if min(bar.open, bar.high, bar.low, bar.close) <= 0 or bar.volume_usd < 0:
            raise PaperRunnerError("Candle contains invalid prices or volume")
        if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(bar.open, bar.close, bar.high):
            raise PaperRunnerError("Candle OHLC bounds are invalid")
        if stamp + timedelta(seconds=CANDLE_SECONDS) <= now:
            clean.append(bar)
    if len(clean) < MIN_HISTORY:
        raise PaperRunnerError(f"Need at least {MIN_HISTORY} completed candles, received {len(clean)}")
    latest_close = clean[-1].timestamp_utc.astimezone(timezone.utc) + timedelta(seconds=CANDLE_SECONDS)
    age = (now - latest_close).total_seconds()
    if age < 0 or age > max_age_seconds:
        raise PaperRunnerError(f"Latest completed candle is stale or future-dated ({age:.0f}s old)")
    # Gaps are acceptable: DEX OHLCV may omit zero-swap intervals. Order and
    # latest-bar freshness are still mandatory; missing rows are never fabricated.
    return clean


def build_strategy_report(*, listing: str, bars: list[CandleBar], now_s: int, venue: str):
    parsed = parse_listing(listing)
    candles = tuple(Candle(
        open_time_s=int(b.timestamp_utc.astimezone(timezone.utc).timestamp()),
        open=float(b.open), high=float(b.high), low=float(b.low),
        close=float(b.close), volume=float(b.volume_usd),
    ) for b in bars)
    report = {
        "listing":{"canonical":parsed.canonical},
        "timeframe_s":CANDLE_SECONDS,
        "reference_time":{"now_s":now_s,"source":"runner-utc-clock"},
        "status":"COMPLETE",
        "stage":"SOLANA_DEX_PAIR_AND_CLOSED_CANDLE_VALIDATION",
        "data_source":"live",
        "provider":{"name":"dexscreener+geckoterminal","venue":venue},
        "pipeline_version":"solana-dex-m5-v1",
        "freshness":{"state":"current"},
        "candles":{"dataset_sha256":None,"raw_sha256":None},
        "error":None,
        "reasons":[],
        "canonical_candles":candles,
    }
    return parsed, report


def load_config(path: str) -> dict:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PaperRunnerError(f"Cannot load pool config: {exc}") from exc
    if config.get("mode") != "PAPER" or config.get("live_trading_enabled") is not False:
        raise PaperRunnerError("Only PAPER with LIVE disabled is accepted")
    if config.get("quote_currency", "USD") != "USD":
        raise PaperRunnerError("The PAPER account is USD-denominated")
    if not isinstance(config.get("pools"), list) or not config["pools"]:
        raise PaperRunnerError("Pool allowlist is empty")
    return config



def compute_performance_metrics(ledger) -> dict:
    """Realized round-trip metrics reconstructed from persisted PAPER fills."""
    lots = {}
    realized = []
    for trade in ledger.get_trades():
        symbol = trade["canonical_symbol"]
        qty = float(trade["approved_qty"])
        gross = float(trade["gross_usd"])
        fee = float(trade["fee_usd"])
        if trade["side"] == "BUY":
            lots.setdefault(symbol, []).append([qty, (gross + fee) / qty])
            continue
        remaining = qty
        pnl = -fee
        queue = lots.setdefault(symbol, [])
        while remaining > 1e-12 and queue:
            lot = queue[0]
            used = min(remaining, lot[0])
            pnl += (float(trade["fill_price_usd"]) - lot[1]) * used
            lot[0] -= used
            remaining -= used
            if lot[0] <= 1e-12:
                queue.pop(0)
        if remaining > 1e-8:
            raise PaperRunnerError("Realized trade history has a SELL without matching BUY cost basis")
        realized.append(pnl)
    wins = sum(1 for value in realized if value > 0)
    gains = sum(value for value in realized if value > 0)
    losses = sum(value for value in realized if value < 0)
    initial = float(ledger.get_initial_cash_usd())
    cumulative, peak, max_drawdown = 0.0, initial, 0.0
    for value in realized:
        cumulative += value
        equity = initial + cumulative
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
    net = sum(realized)
    return {
        "trade_count": len(realized),
        "closed_round_trips": len(realized),
        "win_rate": None if not realized else wins / len(realized),
        "profit_factor": (gains / abs(losses)) if losses < 0 else ("Infinity" if gains > 0 else None),
        "profit_factor_status": "FINITE" if losses < 0 else ("INFINITE_NO_LOSSES" if gains > 0 else "NO_CLOSED_TRADES"),
        "net_return_pct": net / initial,
        "equity_multiplier": max(0.5, (initial + net) / initial),
        "max_drawdown_pct": max_drawdown,
        "realized_net_pnl_usd": net,
    }


def write_status_summary(ledger, mark_prices: dict[str, str], status_path: str, *,
                         run_status: str, pool_evaluations: list[dict]) -> None:
    positions = ledger.get_positions()
    equity = ledger.compute_total_equity_usd(mark_prices)
    recent_decisions = []
    rows = ledger.conn.execute(
        "SELECT timestamp_utc,canonical_symbol,proposal_id,status,detail_json "
        "FROM audit_log WHERE stage='M6_RISK' ORDER BY id DESC LIMIT 20"
    ).fetchall()
    for row in rows:
        try:
            detail = json.loads(row["detail_json"])
        except (TypeError, json.JSONDecodeError):
            detail = {"parse_error": True}
        recent_decisions.append({
            "timestamp_utc": row["timestamp_utc"],
            "listing": row["canonical_symbol"],
            "proposal_id": row["proposal_id"],
            "status": row["status"],
            "decision": detail,
        })
    fills = list(reversed(ledger.get_trades()[-20:]))
    performance = compute_performance_metrics(ledger)
    learning = AdaptiveScorer(ledger).thresholds()
    payload = {
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "PAPER",
        "live_trading_enabled": False,
        "run_status": run_status,
        "cash_usd": ledger.get_cash_usd(),
        "open_positions": [
            {
                "listing": symbol,
                "pool_address": pos.pool_address,
                "quantity": pos.quantity,
                "average_entry_price_usd": pos.avg_entry_price,
                "mark_price_usd": mark_prices.get(symbol),
            }
            for symbol, pos in positions.items()
        ],
        "total_equity_usd": equity,
        "win_rate": performance["win_rate"],
        "profit_factor": performance["profit_factor"],
        "equity_multiplier": performance["equity_multiplier"],
        "max_drawdown_pct": performance["max_drawdown_pct"],
        "performance": performance,
        "adaptive_weights": learning,
        "recent_m6_decisions": recent_decisions,
        "executed_fills": fills,
        "pool_evaluations": pool_evaluations,
    }
    target = Path(status_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)


def run_paper_once(config_path: str, db_path: str, status_path: str = "data/paper_status.json") -> int:
    config = load_config(config_path)
    now = datetime.now(timezone.utc)
    now_s = int(now.timestamp())
    max_age = int(config.get("max_candle_age_seconds", 900))
    active = [p for p in config["pools"] if p.get("enabled") is True]
    if not active:
        raise PaperRunnerError("No enabled approved pools")
    feed = SolanaDexFeed()
    ledger = SqlitePaperLedger(db_path, config.get("initial_cash_usd", "1000"))
    try:
        markets, marks, skipped, evaluations = [], {}, [], []
        snapshots = feed.fetch_pool_metrics_batch(active)
        for pool in active:
            fields = ("m6_listing","base_symbol","quote_symbol","base_token_address","quote_token_address",
                      "pool_address","dex","quantity_step")
            if any(not isinstance(pool.get(k), str) or not pool[k] for k in fields):
                raise PaperRunnerError("Approved pool is missing a required identity or lot field")
            parsed = parse_listing(pool["m6_listing"])
            if (parsed.instrument.asset_class != "crypto" or parsed.market_type != "spot"
                or parsed.instrument.base != pool["base_symbol"].upper()
                or parsed.instrument.quote != pool["quote_symbol"].upper()
                or parsed.venue != pool["dex"].lower()):
                raise PaperRunnerError("Pool config conflicts with canonical M6 listing")
            snapshot = snapshots[pool["pool_address"]]
            try:
                bars = feed.fetch_5m_candles(
                    pool["pool_address"],
                    base_token_address=pool["base_token_address"],
                    limit=60,
                    max_age_seconds=max_age,
                    now_utc=now,
                )
                bars = validate_closed_candles(bars, now_utc=now, max_age_seconds=max_age)
            except StaleCandleDataError as exc:
                skipped.append({
                    "listing": pool["m6_listing"],
                    "status": "NO_TRADE",
                    "reason_codes": ["STALE_CANDLE_DATA"],
                    "observed_metrics_usd": {
                        "liquidity": snapshot.liquidity_usd,
                        "volume_24h": snapshot.volume_24h_usd,
                    },
                    "required_minimums_usd": {
                        "liquidity": float(pool["min_liquidity_usd"]),
                        "volume_24h": float(pool["min_volume_24h_usd"]),
                    },
                    "market_metrics": {
                        "liquidity_usd": snapshot.liquidity_usd,
                        "volume_24h_usd": snapshot.volume_24h_usd,
                        "mark_price_usd": snapshot.mark_price_usd,
                        "feed_divergence_pct": None,
                        "observed_at_utc": snapshot.observed_at_utc.isoformat(),
                        "snapshot_source": snapshot.source,
                        "candle_source": "geckoterminal",
                    },
                    "market_data": {
                        "completed_5m_candles": exc.completed_candle_count,
                        "latest_completed_candle_close_utc": exc.latest_completed_close_utc.isoformat(),
                        "candle_age_seconds": round(exc.age_seconds, 3),
                        "dexscreener_mark_usd": snapshot.mark_price_usd,
                    },
                    "paper_execution": "NOT_ATTEMPTED",
                })
                continue
            candle_mark = bars[-1].close
            divergence = abs(snapshot.mark_price_usd - candle_mark) / candle_mark
            max_divergence = float(pool.get("max_price_divergence_pct", 0.05))
            if not math.isfinite(max_divergence) or max_divergence < 0 or divergence > max_divergence:
                raise PaperRunnerError("DEX Screener and GeckoTerminal marks diverge beyond the configured limit")
            marks[pool["m6_listing"]] = str(candle_mark)
            if snapshot.eligibility_reasons:
                skipped.append({
                    "listing": pool["m6_listing"],
                    "status": "NO_TRADE",
                    "reason_codes": list(snapshot.eligibility_reasons),
                    "observed_metrics_usd": {
                        "liquidity": snapshot.liquidity_usd,
                        "volume_24h": snapshot.volume_24h_usd,
                    },
                    "required_minimums_usd": {
                        "liquidity": float(pool["min_liquidity_usd"]),
                        "volume_24h": float(pool["min_volume_24h_usd"]),
                    },
                    "market_metrics": {
                        "liquidity_usd": snapshot.liquidity_usd,
                        "volume_24h_usd": snapshot.volume_24h_usd,
                        "mark_price_usd": snapshot.mark_price_usd,
                        "feed_divergence_pct": divergence * 100.0,
                        "observed_at_utc": snapshot.observed_at_utc.isoformat(),
                        "snapshot_source": snapshot.source,
                        "candle_source": "geckoterminal",
                    },
                    "market_data": {
                        "completed_5m_candles": len(bars),
                        "latest_completed_candle_close_utc": (bars[-1].timestamp_utc + timedelta(seconds=CANDLE_SECONDS)).isoformat(),
                        "dexscreener_mark_usd": snapshot.mark_price_usd,
                        "geckoterminal_last_close_usd": candle_mark,
                    },
                    "paper_execution": "NOT_ATTEMPTED",
                })
            else:
                markets.append((pool, snapshot, bars))
        skipped_listings = {item["listing"] for item in skipped}
        for symbol in ledger.get_positions():
            if symbol not in marks:
                raise PaperRunnerError(f"Open position {symbol} has no fresh approved-pool mark")
            if symbol in skipped_listings:
                raise PaperRunnerError(f"Open position {symbol} is below market eligibility thresholds; PAPER position management is blocked")

        if not markets:
            write_status_summary(
                ledger, marks, status_path, run_status="NO_ELIGIBLE_POOLS",
                pool_evaluations=skipped,
            )
            for item in skipped:
                print(json.dumps(item, sort_keys=True))
            return 0

        bridge = M6PaperBridge(
            ledger, risk_budget_usd=config.get("risk_budget_usd","10"),
            fee_bps=config.get("paper_fee_bps","25"),
            base_slippage_bps=config.get("base_slippage_bps","15"),
            max_slippage_bps=config.get("max_slippage_bps","250"),
        )
        strategy = SolanaMemeMomentumS1()
        scorer = AdaptiveScorer(ledger)
        performance = compute_performance_metrics(ledger)
        for pool, snapshot, bars in markets:
            listing = pool["m6_listing"]
            divergence = abs(snapshot.mark_price_usd - bars[-1].close) / bars[-1].close
            closes = [bar.close for bar in bars]
            ranges = [max(bars[i].high - bars[i].low,
                           abs(bars[i].high - closes[i-1]),
                           abs(bars[i].low - closes[i-1])) / closes[i]
                      for i in range(1, len(closes))]
            atr_fraction = sum(ranges[-14:]) / min(14, len(ranges))
            volume_baseline = sum(bar.volume_usd for bar in bars[-11:-1]) / 10.0
            volume_ratio = bars[-1].volume_usd / volume_baseline if volume_baseline > 0 else 0.0
            learning_context = AdaptiveScorer.context(
                volume_ratio=volume_ratio, atr_fraction=atr_fraction,
                divergence_fraction=divergence, utc_hour=now.hour,
            )
            learned = scorer.thresholds(learning_context)
            position = ledger.get_positions().get(listing)
            settings = {
                "current_position_qty":0.0 if position is None else position.quantity,
                "avg_entry_price":0.0 if position is None else position.avg_entry_price,
                "available_cash_usd":ledger.get_cash_usd(),
                "allocation_fraction":min(0.25, float(pool.get("allocation_fraction",0.05)) * performance["equity_multiplier"]),
                "stop_loss_pct":float(pool.get("stop_loss_pct",0.08)),
                "take_profit_pct":float(pool.get("take_profit_pct",0.18)),
                "volume_surge_threshold":learned["volume_surge_threshold"],
            }
            parsed, report = build_strategy_report(listing=listing, bars=bars, now_s=now_s, venue=pool["dex"])
            decision = evaluate_report(strategy, parsed, report, settings)
            price_as_of_s = int(bars[-1].timestamp_utc.timestamp()) + CANDLE_SECONDS
            limits = {
                "version":"solana-meme-paper-m6-v1",
                "allowed_asset_classes":["crypto"], "allowed_listings":[listing],
                "max_risk_fraction_per_trade":str(config.get("max_risk_fraction_per_trade","0.01")),
                "max_position_notional":str(config.get("max_position_notional_usd","100")),
                "max_exposure_fraction":str(config.get("max_exposure_fraction","0.25")),
                "quantity_step":pool["quantity_step"], "money_quantum":"0.01",
                "max_price_age_s":max_age, "pyramiding":False,
            }
            result = bridge.evaluate_and_execute(
                strategy_decision=decision, now_s=now_s, price_as_of_s=price_as_of_s,
                mark_prices=marks, pool_address=pool["pool_address"],
                pool_liquidity_usd=snapshot.liquidity_usd, risk_limits=limits,
                data_source="geckoterminal+DEX Screener", learning_context=learning_context,
            )
            evaluation = {
                "listing":listing, "strategy_decision":decision.decision,
                "m6_status":result.risk_decision.status,
                "m6_reason_codes":list(result.risk_decision.reason_codes),
                "market_metrics": {
                    "liquidity_usd":snapshot.liquidity_usd,
                    "volume_24h_usd":snapshot.volume_24h_usd,
                    "mark_price_usd":snapshot.mark_price_usd,
                    "feed_divergence_pct":divergence * 100.0,
                    "observed_at_utc":snapshot.observed_at_utc.isoformat(),
                    "snapshot_source":snapshot.source,
                    "candle_source":"geckoterminal",
                },
                "paper_receipt":None if result.receipt is None else result.receipt.__dict__,
            }
            evaluations.append(evaluation)
            print(json.dumps(evaluation, sort_keys=True))
        for item in skipped:
            print(json.dumps(item, sort_keys=True))
        write_status_summary(
            ledger, marks, status_path, run_status="CYCLE_COMPLETE",
            pool_evaluations=evaluations + skipped,
        )
        return 0
    finally:
        ledger.close()
        feed.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="TMM Solana spot PAPER runner; no LIVE capability")
    parser.add_argument("--paper-once", action="store_true", required=True)
    parser.add_argument("--config", default="config/solana_approved_pools.json")
    parser.add_argument("--db", default="data/tmm_paper.db")
    parser.add_argument("--status", default="data/paper_status.json")
    args = parser.parse_args()
    try:
        return run_paper_once(args.config, args.db, args.status)
    except Exception as exc:
        print(json.dumps({"status":"FAIL_CLOSED","error_type":type(exc).__name__,"error":str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
