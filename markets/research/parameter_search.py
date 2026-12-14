"""Preregistered, training-only parameter research and holdout separation.

This module searches a fixed 54-trial family. Training selection accepts only
training slices; validation accepts only a frozen selection and later slices.
The final holdout is deliberately absent from both interfaces. Results remain
research-only and never grant PAPER or execution authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json
import re
from typing import Mapping, Sequence

from ..candles import Candle
from .ohlcv_simulator import (
    SimulationCostAssumptions,
    SimulationPolicy,
    simulate_compiled_plan,
)
from .rule_contract import CompiledRulePlan, compile_rule_plan
from .statistical_test import MAX_SIGN_TEST_OBSERVATIONS, compute_exact_sign_test
from .strategy_templates import compile_all_strategy_templates


SEARCH_PLAN_ID = "spot_parameter_grid_v1"
ENTRY_SCALE_BPS = (8000, 10000, 12000)
RISK_PRESETS = ((75, 150), (100, 200), (125, 250))
MAX_PARAMETER_TRIALS = 54
DEFAULT_EMBARGO_BARS = 10
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_MARKET_RE = re.compile(r"[A-Z0-9][A-Z0-9._-]{2,31}\Z")


@dataclass(frozen=True)
class ParameterTrial:
    trial_id: str
    strategy_id: str
    entry_scale_bps: int
    stop_loss_bps: int
    take_profit_bps: int
    max_holding_bars: int
    cooldown_bars: int
    parameter_bytes: bytes
    parameter_sha256: str
    compiled_plan: CompiledRulePlan


@dataclass(frozen=True)
class TrialRegistry:
    search_plan_id: str
    trials: tuple[ParameterTrial, ...]
    canonical_bytes: bytes
    sha256: str

    @property
    def trial_count(self) -> int:
        return len(self.trials)


@dataclass(frozen=True)
class ChronologicalPartitions:
    training: tuple[Candle, ...]
    validation: tuple[Candle, ...]
    holdout: tuple[Candle, ...]
    embargo_bars: int
    train_end_index: int
    validation_end_index: int


@dataclass(frozen=True)
class MarketSlice:
    market_id: str
    candles: tuple[Candle, ...]


@dataclass(frozen=True)
class ResearchEvidenceRefs:
    dataset_sha256: str
    source_rights_evidence_sha256: str
    point_in_time_universe_evidence_sha256: str
    cost_evidence_sha256: str


@dataclass(frozen=True)
class TrainingSearchPolicy:
    minimum_markets: int = 10
    minimum_trades_per_market: int = 5
    minimum_total_trades: int = 240


@dataclass(frozen=True)
class TrialTrainingMetrics:
    trial_id: str
    markets_evaluated: int
    markets_with_minimum_trades: int
    total_trades: int
    wins: int
    losses: int
    net_win_rate_pct: Decimal
    net_expectancy_bps: Decimal
    median_market_net_expectancy_bps: Decimal | None
    net_profit_factor: Decimal | None
    maximum_single_market_drawdown_pct: Decimal
    worst_trade_net_bps: Decimal | None


@dataclass(frozen=True)
class MarketBoundary:
    market_id: str
    last_training_open_time_s: int
    interval_seconds: int


@dataclass(frozen=True)
class FrozenTrainingSelection:
    registry_sha256: str
    trial_count: int
    selected_trial_id: str
    dataset_sha256: str
    training_data_sha256: str
    cost_assumptions_sha256: str
    evidence: ResearchEvidenceRefs
    market_ids: tuple[str, ...]
    boundaries: tuple[MarketBoundary, ...]
    embargo_bars: int
    cost_assumption_ids: tuple[str, ...]


@dataclass(frozen=True)
class TrainingSearchResult:
    status: str
    registry_sha256: str
    trial_count: int
    evaluated_trials: int
    cost_assumptions_sha256: str
    training_metrics: tuple[TrialTrainingMetrics, ...]
    selection: FrozenTrainingSelection | None
    evidence_authentication: str = "NOT_PERFORMED_CALLER_REFERENCES_ONLY"
    paper_eligible: bool = False
    execution_authorized: bool = False


@dataclass(frozen=True)
class ValidationPolicy:
    minimum_markets: int = 10
    minimum_trades_per_market: int = 5
    minimum_total_trades: int = 240
    minimum_net_win_rate: Decimal = Decimal("0.70")
    minimum_net_expectancy_bps: Decimal = Decimal("5")
    minimum_net_profit_factor: Decimal = Decimal("1.50")
    maximum_drawdown_pct: Decimal = Decimal("10")
    maximum_worst_trade_loss_bps: Decimal = Decimal("200")
    familywise_alpha: Decimal = Decimal("0.01")


@dataclass(frozen=True)
class ValidationReport:
    status: str
    selected_trial_id: str
    registry_sha256: str
    trial_count_adjustment: int
    markets_evaluated: int
    markets_with_minimum_trades: int
    total_trades: int
    net_win_rate_pct: Decimal
    net_expectancy_bps: Decimal
    net_profit_factor: Decimal | None
    maximum_single_market_drawdown_pct: Decimal
    worst_trade_net_bps: Decimal | None
    raw_sign_test_p_value: Decimal
    familywise_adjusted_p_value: Decimal
    basic_metrics_passed: bool
    familywise_significance_passed: bool
    full_walk_forward_status: str
    final_holdout_consumed: bool = False
    promotion_eligible: bool = False
    paper_eligible: bool = False
    execution_authorized: bool = False


def _finite_decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must not be boolean")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return parsed


def _require_sha256(value: object, field: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _validate_evidence(evidence: ResearchEvidenceRefs) -> None:
    if not isinstance(evidence, ResearchEvidenceRefs):
        raise TypeError("evidence must be ResearchEvidenceRefs")
    _require_sha256(evidence.dataset_sha256, "dataset_sha256")
    _require_sha256(evidence.source_rights_evidence_sha256, "source_rights_evidence_sha256")
    _require_sha256(evidence.point_in_time_universe_evidence_sha256, "point_in_time_universe_evidence_sha256")
    _require_sha256(evidence.cost_evidence_sha256, "cost_evidence_sha256")


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _build_scaled_parameters(template, entry_scale_bps: int) -> bytes:
    document = json.loads(template.parameter_bytes.decode("utf-8"))
    entry_keys = {condition.parameter_key for condition in template.rule_set.entry.conditions}
    for key in entry_keys:
        item = document["parameters"][key]
        raw = item["value"]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError("entry parameter must be a finite JSON number")
        scaled = Decimal(str(raw)) * Decimal(entry_scale_bps) / Decimal("10000")
        if scaled != scaled.to_integral_value():
            raise ValueError("preregistered scale must preserve exact integer thresholds")
        item["value"] = int(scaled)
    return _canonical_json(document)


def build_preregistered_trial_registry() -> TrialRegistry:
    """Build the same bounded trial family and SHA-256 digest on every run."""
    trials: list[ParameterTrial] = []
    for template in compile_all_strategy_templates():
        for scale in ENTRY_SCALE_BPS:
            parameter_bytes = _build_scaled_parameters(template, scale)
            parameter_sha = sha256(parameter_bytes).hexdigest()
            compiled = compile_rule_plan(template.rule_set, parameter_bytes, parameter_sha)
            for stop_bps, target_bps in RISK_PRESETS:
                trial_id = (
                    f"{template.strategy_id}.e{scale}.sl{stop_bps}.tp{target_bps}"
                )
                trials.append(ParameterTrial(
                    trial_id=trial_id,
                    strategy_id=template.strategy_id,
                    entry_scale_bps=scale,
                    stop_loss_bps=stop_bps,
                    take_profit_bps=target_bps,
                    max_holding_bars=10,
                    cooldown_bars=1,
                    parameter_bytes=parameter_bytes,
                    parameter_sha256=parameter_sha,
                    compiled_plan=compiled,
                ))
    trials.sort(key=lambda item: item.trial_id)
    if len(trials) != MAX_PARAMETER_TRIALS:
        raise RuntimeError("preregistered search trial count changed unexpectedly")
    if len({item.trial_id for item in trials}) != len(trials):
        raise RuntimeError("preregistered trial identifiers must be unique")
    manifest = {
        "schema_version": 1,
        "search_plan_id": SEARCH_PLAN_ID,
        "trial_count": len(trials),
        "trials": [{
            "trial_id": item.trial_id,
            "strategy_id": item.strategy_id,
            "entry_scale_bps": item.entry_scale_bps,
            "stop_loss_bps": item.stop_loss_bps,
            "take_profit_bps": item.take_profit_bps,
            "max_holding_bars": item.max_holding_bars,
            "cooldown_bars": item.cooldown_bars,
            "parameter_sha256": item.parameter_sha256,
            "rule_plan_sha256": item.compiled_plan.rule_plan_sha256,
        } for item in trials],
    }
    canonical = _canonical_json(manifest)
    return TrialRegistry(
        search_plan_id=SEARCH_PLAN_ID,
        trials=tuple(trials),
        canonical_bytes=canonical,
        sha256=sha256(canonical).hexdigest(),
    )


def split_chronological_history(
    candles: Sequence[Candle],
    *,
    training_fraction_bps: int = 6000,
    validation_fraction_bps: int = 2000,
    embargo_bars: int = DEFAULT_EMBARGO_BARS,
    minimum_partition_candles: int = 50,
) -> ChronologicalPartitions:
    """Split one market chronologically; embargo bars enter no partition."""
    if isinstance(candles, (str, bytes)) or not isinstance(candles, (tuple, list)):
        raise TypeError("candles must be a tuple or list")
    rows = tuple(candles)
    if any(not isinstance(item, Candle) for item in rows):
        raise TypeError("every candle must be a Candle")
    if isinstance(training_fraction_bps, bool) or not isinstance(training_fraction_bps, int):
        raise ValueError("training_fraction_bps must be an integer")
    if isinstance(validation_fraction_bps, bool) or not isinstance(validation_fraction_bps, int):
        raise ValueError("validation_fraction_bps must be an integer")
    if not 1000 <= training_fraction_bps <= 8000:
        raise ValueError("training_fraction_bps must be between 1000 and 8000")
    if not 1000 <= validation_fraction_bps <= 5000:
        raise ValueError("validation_fraction_bps must be between 1000 and 5000")
    if training_fraction_bps + validation_fraction_bps >= 9500:
        raise ValueError("training and validation fractions must leave a holdout")
    if isinstance(embargo_bars, bool) or not isinstance(embargo_bars, int) or embargo_bars < 1:
        raise ValueError("embargo_bars must be a positive integer")
    if isinstance(minimum_partition_candles, bool) or not isinstance(minimum_partition_candles, int) or minimum_partition_candles < 21:
        raise ValueError("minimum_partition_candles must be at least 21")
    if len(rows) < minimum_partition_candles * 3 + embargo_bars * 2:
        raise ValueError("history is too short for three partitions and two embargoes")

    deltas = [
        rows[index].open_time_s - rows[index - 1].open_time_s
        for index in range(1, len(rows))
    ]
    if any(delta <= 0 for delta in deltas) or len(set(deltas)) != 1:
        raise ValueError("candles must be strictly increasing and evenly spaced")

    train_end = len(rows) * training_fraction_bps // 10000
    validation_end = len(rows) * (training_fraction_bps + validation_fraction_bps) // 10000
    validation_start = train_end + embargo_bars
    holdout_start = validation_end + embargo_bars
    training = rows[:train_end]
    validation = rows[validation_start:validation_end]
    holdout = rows[holdout_start:]
    if min(len(training), len(validation), len(holdout)) < minimum_partition_candles:
        raise ValueError("each partition must meet minimum_partition_candles")
    return ChronologicalPartitions(
        training=training,
        validation=validation,
        holdout=holdout,
        embargo_bars=embargo_bars,
        train_end_index=train_end,
        validation_end_index=validation_end,
    )


def _validate_market_slices(
    markets: Sequence[MarketSlice],
    *,
    minimum_candles: int = 50,
) -> tuple[MarketSlice, ...]:
    if isinstance(markets, (str, bytes)) or not isinstance(markets, (tuple, list)):
        raise TypeError("markets must be a tuple or list of MarketSlice")
    rows = tuple(markets)
    if not rows:
        raise ValueError("at least one market slice is required")
    ids = []
    for market in rows:
        if not isinstance(market, MarketSlice):
            raise TypeError("every market must be MarketSlice")
        if not isinstance(market.market_id, str) or _MARKET_RE.fullmatch(market.market_id) is None:
            raise ValueError("market_id must be a canonical uppercase identifier")
        if not isinstance(market.candles, tuple) or len(market.candles) < minimum_candles:
            raise ValueError("market candles must be an immutable tuple with sufficient history")
        if any(not isinstance(item, Candle) for item in market.candles):
            raise TypeError("every market candle must be Candle")
        times = [item.open_time_s for item in market.candles]
        deltas = [times[index] - times[index - 1] for index in range(1, len(times))]
        if not deltas or any(delta <= 0 for delta in deltas) or len(set(deltas)) != 1:
            raise ValueError("each market slice must have a positive, constant candle interval")
        ids.append(market.market_id)
    if len(set(ids)) != len(ids):
        raise ValueError("market identifiers must be unique")
    intervals = {
        market.candles[1].open_time_s - market.candles[0].open_time_s
        for market in rows
    }
    if len(intervals) != 1:
        raise ValueError("all market slices must use one common candle interval")
    return tuple(sorted(rows, key=lambda item: item.market_id))


def cost_assumptions_sha256(
    costs_by_market: Mapping[str, SimulationCostAssumptions],
) -> str:
    """Hash exact explicit costs; this does not authenticate their source."""
    if not isinstance(costs_by_market, Mapping) or not costs_by_market:
        raise ValueError("costs_by_market must be a non-empty mapping")
    entries = []
    for market_id in sorted(costs_by_market):
        costs = costs_by_market[market_id]
        if not isinstance(market_id, str) or _MARKET_RE.fullmatch(market_id) is None:
            raise ValueError("cost map contains an invalid market identifier")
        if not isinstance(costs, SimulationCostAssumptions):
            raise TypeError("every cost entry must be SimulationCostAssumptions")
        values = {}
        for field in ("fee_cost_bps", "spread_cost_bps", "slippage_cost_bps", "market_impact_cost_bps"):
            value = _finite_decimal(getattr(costs, field), field)
            if value < 0:
                raise ValueError("cost assumptions must be nonnegative")
            values[field] = str(value)
        if not isinstance(costs.assumption_id, str) or not costs.assumption_id.strip():
            raise ValueError("cost assumption_id is required")
        entries.append({
            "market_id": market_id,
            "assumption_id": costs.assumption_id,
            "components_bps": values,
        })
    return sha256(_canonical_json(entries)).hexdigest()


def _dataset_slice_sha256(markets: tuple[MarketSlice, ...]) -> str:
    digest = sha256()
    for market in markets:
        digest.update(market.market_id.encode("ascii"))
        digest.update(b"\0")
        for candle in market.candles:
            digest.update(candle.to_json().encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal("2")


def _drawdown_pct(returns: Sequence[Decimal]) -> Decimal:
    with localcontext() as context:
        context.prec = 40
        equity = Decimal("1")
        peak = Decimal("1")
        maximum = Decimal("0")
        for result in returns:
            equity *= Decimal("1") + result / Decimal("10000")
            peak = max(peak, equity)
            if peak > 0:
                maximum = max(maximum, (peak - equity) / peak * Decimal("100"))
        return maximum


def _collect_trial_returns(
    trial: ParameterTrial,
    markets: tuple[MarketSlice, ...],
    costs_by_market: Mapping[str, SimulationCostAssumptions],
) -> dict[str, tuple[Decimal, ...]]:
    output: dict[str, tuple[Decimal, ...]] = {}
    for market in markets:
        simulation = simulate_compiled_plan(
            trial.compiled_plan,
            market.candles,
            SimulationPolicy(
                stop_loss_bps=Decimal(trial.stop_loss_bps),
                take_profit_bps=Decimal(trial.take_profit_bps),
                max_holding_bars=trial.max_holding_bars,
                cooldown_bars=trial.cooldown_bars,
            ),
            costs_by_market[market.market_id],
        )
        output[market.market_id] = tuple(item.net_return_bps for item in simulation.trades)
    return output


def _metrics(
    trial_id: str,
    returns_by_market: Mapping[str, tuple[Decimal, ...]],
    policy: TrainingSearchPolicy | ValidationPolicy,
) -> TrialTrainingMetrics:
    all_returns = [value for values in returns_by_market.values() for value in values]
    covered = [
        values for values in returns_by_market.values()
        if len(values) >= policy.minimum_trades_per_market
    ]
    count = len(all_returns)
    wins = sum(value > 0 for value in all_returns)
    losses = sum(value < 0 for value in all_returns)
    net_expectancy = sum(all_returns, Decimal("0")) / count if count else Decimal("0")
    net_profit = sum((value for value in all_returns if value > 0), Decimal("0"))
    net_loss = abs(sum((value for value in all_returns if value < 0), Decimal("0")))
    profit_factor = net_profit / net_loss if net_loss else None
    market_expectancies = [
        sum(values, Decimal("0")) / len(values) for values in covered
    ]
    drawdowns = [_drawdown_pct(values) for values in returns_by_market.values() if values]
    worst = min(all_returns) if all_returns else None
    return TrialTrainingMetrics(
        trial_id=trial_id,
        markets_evaluated=len(returns_by_market),
        markets_with_minimum_trades=len(covered),
        total_trades=count,
        wins=wins,
        losses=losses,
        net_win_rate_pct=(Decimal(wins) / count * Decimal("100")) if count else Decimal("0"),
        net_expectancy_bps=net_expectancy,
        median_market_net_expectancy_bps=_median(market_expectancies),
        net_profit_factor=profit_factor,
        maximum_single_market_drawdown_pct=max(drawdowns, default=Decimal("0")),
        worst_trade_net_bps=worst,
    )


def run_training_only_search(
    registry: TrialRegistry,
    training_markets: Sequence[MarketSlice],
    costs_by_market: Mapping[str, SimulationCostAssumptions],
    evidence: ResearchEvidenceRefs,
    *,
    policy: TrainingSearchPolicy = TrainingSearchPolicy(),
    embargo_bars: int = DEFAULT_EMBARGO_BARS,
) -> TrainingSearchResult:
    """Rank the fixed family using only caller-supplied training slices."""
    if not isinstance(registry, TrialRegistry) or registry.search_plan_id != SEARCH_PLAN_ID:
        raise TypeError("registry must be the canonical preregistered trial registry")
    if len(registry.trials) != MAX_PARAMETER_TRIALS or sha256(registry.canonical_bytes).hexdigest() != registry.sha256:
        raise ValueError("trial registry digest or fixed trial count is invalid")
    _validate_evidence(evidence)
    if not isinstance(policy, TrainingSearchPolicy):
        raise TypeError("policy must be TrainingSearchPolicy")
    for field in ("minimum_markets", "minimum_trades_per_market", "minimum_total_trades"):
        value = getattr(policy, field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer")
    if isinstance(embargo_bars, bool) or not isinstance(embargo_bars, int) or embargo_bars < 1:
        raise ValueError("embargo_bars must be a positive integer")

    markets = _validate_market_slices(training_markets)
    if set(costs_by_market) != {item.market_id for item in markets}:
        raise ValueError("cost assumptions must cover exactly the training market set")
    cost_digest = cost_assumptions_sha256(costs_by_market)
    metrics: list[TrialTrainingMetrics] = []
    for trial in registry.trials:
        trial_returns = _collect_trial_returns(trial, markets, costs_by_market)
        metrics.append(_metrics(trial.trial_id, trial_returns, policy))

    eligible = [
        item for item in metrics
        if item.markets_with_minimum_trades >= policy.minimum_markets
        and item.total_trades >= policy.minimum_total_trades
        and item.median_market_net_expectancy_bps is not None
        and item.median_market_net_expectancy_bps > 0
        and item.net_expectancy_bps > 0
        and item.net_profit_factor is not None
        and item.net_profit_factor > 1
    ]
    eligible.sort(key=lambda item: (
        -(item.median_market_net_expectancy_bps or Decimal("-Infinity")),
        -item.net_expectancy_bps,
        -(item.net_profit_factor or Decimal("0")),
        item.maximum_single_market_drawdown_pct,
        item.trial_id,
    ))

    selection = None
    status = "NO_POSITIVE_TRAINING_CANDIDATE"
    if eligible:
        winner = eligible[0]
        boundaries = tuple(
            MarketBoundary(
                market_id=item.market_id,
                last_training_open_time_s=item.candles[-1].open_time_s,
                interval_seconds=item.candles[1].open_time_s - item.candles[0].open_time_s,
            )
            for item in markets
        )
        assumption_ids = tuple(sorted({
            costs_by_market[item.market_id].assumption_id for item in markets
        }))
        selection = FrozenTrainingSelection(
            registry_sha256=registry.sha256,
            trial_count=registry.trial_count,
            selected_trial_id=winner.trial_id,
            dataset_sha256=evidence.dataset_sha256,
            training_data_sha256=_dataset_slice_sha256(markets),
            cost_assumptions_sha256=cost_digest,
            evidence=evidence,
            market_ids=tuple(item.market_id for item in markets),
            boundaries=boundaries,
            embargo_bars=embargo_bars,
            cost_assumption_ids=assumption_ids,
        )
        status = "FROZEN_CANDIDATE_FOR_UNTOUCHED_VALIDATION_ONLY"

    return TrainingSearchResult(
        status=status,
        registry_sha256=registry.sha256,
        trial_count=registry.trial_count,
        evaluated_trials=len(metrics),
        cost_assumptions_sha256=cost_digest,
        training_metrics=tuple(metrics),
        selection=selection,
    )


def validate_frozen_candidate(
    registry: TrialRegistry,
    selection: FrozenTrainingSelection,
    validation_markets: Sequence[MarketSlice],
    costs_by_market: Mapping[str, SimulationCostAssumptions],
    evidence: ResearchEvidenceRefs,
    *,
    policy: ValidationPolicy = ValidationPolicy(),
) -> ValidationReport:
    """Evaluate one frozen candidate on later data; never retune or read holdout."""
    if not isinstance(registry, TrialRegistry) or not isinstance(selection, FrozenTrainingSelection):
        raise TypeError("registry and frozen selection have invalid types")
    if registry.sha256 != selection.registry_sha256 or registry.trial_count != selection.trial_count:
        raise ValueError("validation registry differs from the frozen training registry")
    if sha256(registry.canonical_bytes).hexdigest() != registry.sha256:
        raise ValueError("validation registry digest is invalid")
    _validate_evidence(evidence)
    if evidence != selection.evidence:
        raise ValueError("validation evidence references differ from the frozen training evidence")
    if not isinstance(policy, ValidationPolicy):
        raise TypeError("policy must be ValidationPolicy")
    markets = _validate_market_slices(validation_markets)
    if tuple(item.market_id for item in markets) != selection.market_ids:
        raise ValueError("validation markets must match the frozen training market set")
    if set(costs_by_market) != set(selection.market_ids):
        raise ValueError("validation costs must cover exactly the frozen market set")
    if cost_assumptions_sha256(costs_by_market) != selection.cost_assumptions_sha256:
        raise ValueError("validation cost assumptions differ from the frozen training assumptions")
    current_cost_ids = tuple(sorted({
        costs_by_market[item.market_id].assumption_id for item in markets
    }))
    if current_cost_ids != selection.cost_assumption_ids:
        raise ValueError("validation cost assumption identifiers differ from training")
    boundaries = {item.market_id: item for item in selection.boundaries}
    for market in markets:
        boundary = boundaries.get(market.market_id)
        if boundary is None:
            raise ValueError("missing frozen market boundary")
        interval = market.candles[1].open_time_s - market.candles[0].open_time_s
        if interval != boundary.interval_seconds:
            raise ValueError("validation candle interval differs from training")
        required_gap = (selection.embargo_bars + 1) * interval
        if market.candles[0].open_time_s - boundary.last_training_open_time_s < required_gap:
            raise ValueError("validation data overlaps the training interval or embargo")

    trial = next((item for item in registry.trials if item.trial_id == selection.selected_trial_id), None)
    if trial is None:
        raise ValueError("frozen trial identifier is absent from the registered family")

    returns_by_market = _collect_trial_returns(trial, markets, costs_by_market)
    summary = _metrics(trial.trial_id, returns_by_market, policy)
    all_returns = tuple(value for rows in returns_by_market.values() for value in rows)
    sign_test_ok = len(all_returns) <= MAX_SIGN_TEST_OBSERVATIONS
    if sign_test_ok:
        sign_test = compute_exact_sign_test(all_returns)
        raw_p = sign_test.p_value
        adjusted = min(Decimal("1"), raw_p * Decimal(registry.trial_count))
        significance_passed = adjusted <= _finite_decimal(policy.familywise_alpha, "familywise_alpha")
    else:
        raw_p = Decimal("1")
        adjusted = Decimal("1")
        significance_passed = False

    basic_passed = (
        summary.markets_with_minimum_trades >= policy.minimum_markets
        and summary.total_trades >= policy.minimum_total_trades
        and summary.net_win_rate_pct >= _finite_decimal(policy.minimum_net_win_rate, "minimum_net_win_rate") * Decimal("100")
        and summary.net_expectancy_bps >= _finite_decimal(policy.minimum_net_expectancy_bps, "minimum_net_expectancy_bps")
        and summary.net_profit_factor is not None
        and summary.net_profit_factor >= _finite_decimal(policy.minimum_net_profit_factor, "minimum_net_profit_factor")
        and summary.maximum_single_market_drawdown_pct <= _finite_decimal(policy.maximum_drawdown_pct, "maximum_drawdown_pct")
        and summary.worst_trade_net_bps is not None
        and summary.worst_trade_net_bps >= -_finite_decimal(policy.maximum_worst_trade_loss_bps, "maximum_worst_trade_loss_bps")
    )
    if not sign_test_ok:
        status = "BLOCKED_SIGN_TEST_SAMPLE_LIMIT"
    elif basic_passed and significance_passed:
        status = "PRELIMINARY_SINGLE_SPLIT_METRICS_PASS_FULL_WALK_FORWARD_REQUIRED"
    else:
        status = "VALIDATION_METRICS_FAILED"

    return ValidationReport(
        status=status,
        selected_trial_id=trial.trial_id,
        registry_sha256=registry.sha256,
        trial_count_adjustment=registry.trial_count,
        markets_evaluated=summary.markets_evaluated,
        markets_with_minimum_trades=summary.markets_with_minimum_trades,
        total_trades=summary.total_trades,
        net_win_rate_pct=summary.net_win_rate_pct,
        net_expectancy_bps=summary.net_expectancy_bps,
        net_profit_factor=summary.net_profit_factor,
        maximum_single_market_drawdown_pct=summary.maximum_single_market_drawdown_pct,
        worst_trade_net_bps=summary.worst_trade_net_bps,
        raw_sign_test_p_value=raw_p,
        familywise_adjusted_p_value=adjusted,
        basic_metrics_passed=basic_passed,
        familywise_significance_passed=significance_passed,
        full_walk_forward_status="NOT_EVALUATED_REQUIRES_FOUR_REGIMES_AND_CHRONOLOGICAL_FOLDS",
    )
