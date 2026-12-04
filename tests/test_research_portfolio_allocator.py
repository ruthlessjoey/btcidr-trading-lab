from __future__ import annotations

import unittest
from dataclasses import replace
from decimal import Decimal

from markets.research.portfolio_allocator import (
    PortfolioPolicy,
    PortfolioState,
    StrategyCandidate,
    allocate_portfolio,
)


def policy():
    return PortfolioPolicy(
        max_total_exposure_usd=Decimal("1000"),
        max_position_usd=Decimal("300"),
        max_strategy_exposure_usd=Decimal("500"),
        max_correlation_group_exposure_usd=Decimal("400"),
        max_open_positions=3,
        max_daily_loss_usd=Decimal("100"),
        max_drawdown_pct=Decimal("10"),
        min_conservative_net_edge_bps=Decimal("20"),
    )


def candidate(candidate_id="asset-a", strategy_id="volume_ignition", group="sol-meme-a",
              edge="80", uncertainty="20", requested="500", liquidity="450"):
    return StrategyCandidate(
        candidate_id=candidate_id,
        strategy_id=strategy_id,
        correlation_group=group,
        expected_net_edge_bps=Decimal(edge),
        edge_uncertainty_bps=Decimal(uncertainty),
        requested_notional_usd=Decimal(requested),
        liquidity_cap_usd=Decimal(liquidity),
    )


class PortfolioAllocatorTests(unittest.TestCase):
    def test_proposal_is_capped_by_position_and_liquidity(self):
        result = allocate_portfolio((candidate(),), policy())
        self.assertEqual(result.total_proposed_notional_usd, Decimal("300"))
        self.assertEqual(result.decisions[0].proposed_notional_usd, Decimal("300"))
        self.assertEqual(result.decisions[0].reason_code, "ALLOCATED")
        self.assertFalse(result.execution_authorized)
        self.assertFalse(result.paper_eligible)

    def test_conservative_edge_subtracts_uncertainty(self):
        result = allocate_portfolio((candidate(edge="55", uncertainty="40"),), policy())
        self.assertEqual(result.decisions[0].conservative_net_edge_bps, Decimal("15"))
        self.assertEqual(result.decisions[0].reason_code, "NET_EDGE_BELOW_FLOOR")
        self.assertEqual(result.total_proposed_notional_usd, Decimal("0"))

    def test_candidate_order_is_deterministic_by_conservative_edge(self):
        weaker = candidate("b", edge="60", uncertainty="30")
        stronger = candidate("a", edge="90", uncertainty="20")
        result = allocate_portfolio((weaker, stronger), policy())
        self.assertEqual(result.decisions[0].candidate_id, "a")
        self.assertEqual(result.decisions[1].candidate_id, "b")

    def test_total_exposure_cap_is_enforced(self):
        items = (candidate("a", group="g1"), candidate("b", group="g2"), candidate("c", group="g3"))
        result = allocate_portfolio(items, replace(policy(), max_total_exposure_usd=Decimal("350")))
        self.assertEqual(result.total_proposed_notional_usd, Decimal("350"))
        self.assertEqual(result.decisions[2].reason_code, "PORTFOLIO_RISK_CAP")

    def test_strategy_exposure_cap_is_enforced(self):
        items = (candidate("a", group="g1"), candidate("b", group="g2"))
        state = PortfolioState(strategy_exposure_usd={"volume_ignition": Decimal("250")})
        result = allocate_portfolio(items, policy(), state)
        self.assertEqual(result.total_proposed_notional_usd, Decimal("250"))
        self.assertEqual(result.decisions[0].proposed_notional_usd, Decimal("250"))
        self.assertEqual(result.decisions[1].reason_code, "PORTFOLIO_RISK_CAP")

    def test_correlation_group_cap_is_enforced(self):
        items = (candidate("a", group="same"), candidate("b", group="same"))
        result = allocate_portfolio(items, policy())
        self.assertEqual(result.total_proposed_notional_usd, Decimal("400"))
        self.assertEqual(result.decisions[1].proposed_notional_usd, Decimal("100"))
        self.assertEqual(result.decisions[1].reason_code, "ALLOCATED")

    def test_open_position_limit_is_enforced(self):
        items = (candidate("a", group="g1"), candidate("b", group="g2"))
        state = PortfolioState(open_positions=2)
        result = allocate_portfolio(items, policy(), state)
        self.assertEqual(result.total_proposed_notional_usd, Decimal("300"))
        self.assertEqual(result.decisions[1].reason_code, "OPEN_POSITION_LIMIT")

    def test_daily_loss_stop_blocks_all_allocations(self):
        state = PortfolioState(daily_loss_usd=Decimal("100"))
        result = allocate_portfolio((candidate(),), policy(), state)
        self.assertEqual(result.total_proposed_notional_usd, Decimal("0"))
        self.assertEqual(result.decisions[0].reason_code, "DAILY_LOSS_LIMIT")

    def test_drawdown_stop_blocks_all_allocations(self):
        state = PortfolioState(drawdown_pct=Decimal("10"))
        result = allocate_portfolio((candidate(),), policy(), state)
        self.assertEqual(result.total_proposed_notional_usd, Decimal("0"))
        self.assertEqual(result.decisions[0].reason_code, "DRAWDOWN_LIMIT")

    def test_existing_total_exposure_reduces_available_budget(self):
        state = PortfolioState(total_exposure_usd=Decimal("850"))
        result = allocate_portfolio((candidate(),), policy(), state)
        self.assertEqual(result.total_proposed_notional_usd, Decimal("150"))

    def test_all_six_research_strategy_families_are_supported(self):
        names = (
            "launch_stabilization", "volume_ignition", "breakout_retest",
            "trend_continuation", "volatility_expansion", "pullback_continuation",
        )
        items = tuple(candidate(str(i), name, f"group-{i}") for i, name in enumerate(names))
        result = allocate_portfolio(items, policy())
        self.assertEqual(len(result.decisions), 6)
        self.assertTrue(all(not d.execution_authorized and not d.paper_eligible for d in result.decisions))

    def test_duplicate_candidate_is_rejected_to_prevent_double_counting(self):
        with self.assertRaises(ValueError):
            allocate_portfolio((candidate(), candidate(strategy_id="breakout_retest")), policy())

    def test_unknown_strategy_is_rejected(self):
        with self.assertRaises(ValueError):
            allocate_portfolio((candidate(strategy_id="martingale"),), policy())

    def test_invalid_numeric_input_is_rejected(self):
        item = replace(candidate(), requested_notional_usd=Decimal("NaN"))
        with self.assertRaises(ValueError):
            allocate_portfolio((item,), policy())

    def test_candidates_must_be_a_tuple(self):
        with self.assertRaises(TypeError):
            allocate_portfolio([candidate()], policy())


if __name__ == "__main__":
    unittest.main()
