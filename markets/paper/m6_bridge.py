"""M5-to-M6 adapter. Every PAPER fill is gated by the actual M6 evaluator."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN

from markets.identity import parse_listing
from markets.risk.config import build_risk_config
from markets.risk.engine import evaluate_risk
from markets.risk.model import AccountSnapshot, PositionState, PriceObservation, RiskRequest
from markets.strategies.contract import BUY, HOLD, SELL
from markets.strategies.decision import StrategyDecision


class RiskGateViolation(RuntimeError):
    """A PAPER proposal attempted to bypass M6 or violate its approval."""


class M6BridgeError(RuntimeError):
    """Input cannot be mapped safely to the real M6 contract."""


def _d(value, field: str, positive: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise M6BridgeError(f"{field} must be a finite decimal")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise M6BridgeError(f"{field} must be a finite decimal") from exc
    if not result.is_finite() or (result <= 0 if positive else result < 0):
        raise M6BridgeError(f"{field} is outside its permitted range")
    return result


def _decision_dict(decision):
    if callable(getattr(decision, "to_dict", None)):
        return decision.to_dict()
    if is_dataclass(decision):
        return asdict(decision)
    raise M6BridgeError("M6 decision is not serializable")


@dataclass(frozen=True)
class PaperExecutionReceipt:
    proposal_id: str
    listing: str
    side: str
    approved_quantity: str
    mark_price_usd: str
    fill_price_usd: str
    gross_usd: str
    fee_usd: str
    slippage_usd: str


@dataclass(frozen=True)
class PaperBridgeResult:
    proposal_id: str
    risk_decision: object
    receipt: PaperExecutionReceipt | None


class M6PaperBridge:
    """Only supported route from a real M5 StrategyDecision to a SQLite PAPER fill."""

    def __init__(
        self, ledger, *, risk_budget_usd: object = "10", fee_bps: object = "25",
        base_slippage_bps: object = "15", max_slippage_bps: object = "250",
    ):
        self.ledger = ledger
        self.risk_budget_usd = _d(risk_budget_usd, "risk_budget_usd", True)
        self.fee_bps = _d(fee_bps, "fee_bps")
        self.base_slippage_bps = _d(base_slippage_bps, "base_slippage_bps")
        self.max_slippage_bps = _d(max_slippage_bps, "max_slippage_bps", True)

    def build_account_snapshot(self, mark_prices: dict[str, object], risk_config) -> AccountSnapshot:
        cash = _d(self.ledger.get_cash_usd(), "ledger cash")
        positions, marked = [], Decimal("0")
        for symbol, position in self.ledger.get_positions().items():
            parse_listing(symbol)
            if symbol not in mark_prices:
                raise M6BridgeError(f"No fresh USD mark for open position {symbol}")
            quantity = _d(position.quantity, f"{symbol}.quantity", True)
            mark = _d(mark_prices[symbol], f"{symbol}.mark", True)
            marked += quantity * mark
            positions.append(PositionState(symbol, format(quantity, "f"), format(mark, "f")))
        equity = cash + marked
        if equity <= 0:
            raise M6BridgeError("Account equity must be positive")
        budget = min(self.risk_budget_usd, equity * Decimal(str(risk_config.max_risk_fraction_per_trade)))
        if budget <= 0:
            raise M6BridgeError("Risk budget must be positive")
        return AccountSnapshot(
            equity=format(equity, "f"), cash=format(cash, "f"), risk_budget=format(budget, "f"),
            positions=tuple(positions), pending=tuple(),
        )

    def evaluate_and_execute(
        self, *, strategy_decision: StrategyDecision, now_s: int, price_as_of_s: int,
        mark_prices: dict[str, object], pool_address: str, pool_liquidity_usd: object,
        risk_limits: dict[str, object], data_source: str,
        learning_context: dict | None = None,
    ) -> PaperBridgeResult:
        if not isinstance(strategy_decision, StrategyDecision):
            raise M6BridgeError("A real M5 StrategyDecision instance is required")
        listing_text = strategy_decision.listing
        listing = parse_listing(listing_text)
        if listing.instrument.asset_class != "crypto" or listing.market_type != "spot":
            raise RiskGateViolation("Only crypto spot listings are supported")
        side = strategy_decision.decision
        if side not in (BUY, SELL, HOLD):
            raise M6BridgeError(f"Unsupported M5 decision: {side}")
        if strategy_decision.provenance.get("data_status") != "COMPLETE":
            raise RiskGateViolation("Only M5 decisions based on COMPLETE data may reach M6")

        mapping = dict(risk_limits)
        mapping.update({"allowed_asset_classes":["crypto"], "allowed_listings":[listing_text]})
        risk_config = build_risk_config(mapping)
        indicators = strategy_decision.indicators
        mark = _d(indicators.get("mark_price_usd"), "M5 mark", True)
        if listing_text not in mark_prices:
            raise M6BridgeError("Current listing is missing its market mark")
        raw_mark = _d(mark_prices[listing_text], "account mark", True)
        # M5 StrategyDecision intentionally rounds all float indicators to eight
        # decimal places. Require the market mark to round to exactly that value,
        # then use the same normalized value for M6 price and account valuation.
        normalized_mark = Decimal(str(round(float(raw_mark), 8)))
        if normalized_mark != mark:
            raise M6BridgeError("M5 mark differs from the source market mark at M5 precision")
        account_marks = dict(mark_prices)
        account_marks[listing_text] = format(mark, "f")
        requested = None
        stop = None
        if side in (BUY, SELL):
            raw_quantity = _d(indicators.get("requested_quantity"), "M5 requested quantity", True)
            requested = (raw_quantity / risk_config.quantity_step).to_integral_value(rounding=ROUND_DOWN) * risk_config.quantity_step
            if requested <= 0:
                raise M6BridgeError("M5 quantity rounds down to zero")
        if side == BUY:
            stop = _d(indicators.get("stop_price_usd"), "M5 stop price", True)

        account = self.build_account_snapshot(account_marks, risk_config)
        request = RiskRequest(
            strategy_decision=strategy_decision,
            listing=listing_text,
            price=PriceObservation(listing_text, format(mark, "f"), price_as_of_s, data_source),
            now_s=now_s,
            account=account,
            requested_quantity=None if requested is None else format(requested, "f"),
            stop_price=None if stop is None else format(stop, "f"),
        )
        seed = f"{listing_text}|{side}|{strategy_decision.reference_open_s}|{strategy_decision.config_fingerprint}"
        proposal_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        context = learning_context if learning_context is not None else {
            "context_available":False, "volume_bucket":"unknown", "atr_regime":"unknown",
            "divergence_bucket":"unknown", "utc_hour_bucket":"unknown",
        }
        self.ledger.log_learning_proposal(proposal_id, listing_text, context)
        if proposal_id in self.ledger.get_seen_proposal_ids():
            self.ledger.log_audit(listing_text, "BROKER", "REJECTED_DUPLICATE", {"proposal_id":proposal_id}, proposal_id)
            raise RiskGateViolation("Duplicate PAPER proposal rejected")

        # This is the actual markets/risk/engine.py function. No mocks or injected evaluator.
        decision = evaluate_risk(request, risk_config)
        self.ledger.log_audit(listing_text, "M6_RISK", decision.status, _decision_dict(decision), proposal_id)
        if decision.status != "ELIGIBLE":
            return PaperBridgeResult(proposal_id, decision, None)
        if side == HOLD:
            raise RiskGateViolation("M6 must never authorize a HOLD fill")

        approved = _d(decision.approved_quantity, "M6 approved quantity", True)
        permitted = _d(decision.permitted_quantity, "M6 permitted quantity", True)
        asked = _d(decision.requested_quantity, "M6 requested quantity", True)
        if approved > asked or approved > permitted:
            raise RiskGateViolation("M6 approved quantity exceeds request or permitted cap")

        liquidity = _d(pool_liquidity_usd, "pool liquidity", True)
        impact_bps = self.base_slippage_bps + (approved * mark / liquidity * Decimal("10000"))
        if impact_bps > self.max_slippage_bps:
            self.ledger.log_audit(listing_text, "PAPER_COST_GATE", "REJECTED_EXCESSIVE_SLIPPAGE",
                                  {"estimated_slippage_bps":str(impact_bps)}, proposal_id)
            return PaperBridgeResult(proposal_id, decision, None)
        slip_fraction = impact_bps / Decimal("10000")
        fill = mark * (Decimal("1") + slip_fraction if side == BUY else Decimal("1") - slip_fraction)
        if fill <= 0:
            raise RiskGateViolation("Simulated fill price is invalid")
        gross = approved * fill
        fee = gross * self.fee_bps / Decimal("10000")
        slippage = abs(fill - mark) * approved
        if side == BUY and gross + fee > _d(account.cash, "M6 cash"):
            self.ledger.log_audit(listing_text, "PAPER_COST_GATE", "REJECTED_COSTS_EXCEED_CASH",
                                  {"total_cost_usd":str(gross + fee), "cash_usd":account.cash}, proposal_id)
            return PaperBridgeResult(proposal_id, decision, None)
        if side == SELL:
            held = self.ledger.get_positions().get(listing_text)
            if held is None or approved > _d(held.quantity, "held quantity"):
                raise RiskGateViolation("M6-approved SELL exceeds the authoritative long position")

        self.ledger.record_fill(
            proposal_id=proposal_id, canonical_symbol=listing_text, pool_address=pool_address,
            side=side, requested_qty=format(asked, "f"), approved_qty=format(approved, "f"),
            fill_price_usd=format(fill, "f"), fee_usd=format(fee, "f"),
            slippage_usd=format(slippage, "f"), m6_decision=decision,
        )
        receipt = PaperExecutionReceipt(
            proposal_id, listing_text, side, format(approved, "f"), format(mark, "f"),
            format(fill, "f"), format(gross, "f"), format(fee, "f"), format(slippage, "f"),
        )
        self.ledger.log_audit(listing_text, "PAPER_FILL", "EXECUTED", receipt.__dict__, proposal_id)
        return PaperBridgeResult(proposal_id, decision, receipt)
