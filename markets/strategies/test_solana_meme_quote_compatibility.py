"""Focused compatibility regression tests for the Solana meme strategy.

These tests exercise only M5 identity/strategy modules; they do not import M6 risk code.
"""
import unittest

from markets.identity import parse_listing
from markets.candles import Candle
from markets.strategies.meme_momentum_s1 import (
    SolanaMemeMomentumS1,
    evaluate_meme_momentum,
)


class SolanaMemeQuoteCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.strategy = SolanaMemeMomentumS1()

    def test_sol_quote_is_supported(self):
        listing = parse_listing("crypto:orca-spot:PUMP-SOL")
        self.assertEqual(self.strategy.compatibility_problems(listing, 300), [])

    def test_usdc_quote_is_supported(self):
        listing = parse_listing("crypto:raydium-spot:TRUMP-USDC")
        self.assertEqual(self.strategy.compatibility_problems(listing, 300), [])

    def test_unapproved_quote_asset_remains_rejected(self):
        listing = parse_listing("crypto:raydium-spot:TRUMP-USDT")
        self.assertTrue(self.strategy.compatibility_problems(listing, 300))

    def test_strategy_refuses_missing_volume_instead_of_coercing_to_zero(self):
        candles = tuple(
            Candle(index * 300, 1.0, 1.01, 0.99, 1.0, None if index == 12 else 100.0)
            for index in range(1, 25)
        )
        with self.assertRaisesRegex(ValueError, "requires volume on every candle"):
            self.strategy.evaluate(self.strategy.normalize_config(None), candles)

    def test_pure_momentum_function_refuses_missing_volume(self):
        closes = [1.0 + index * 0.001 for index in range(24)]
        volumes = [100.0] * 23 + [None]
        with self.assertRaisesRegex(ValueError, "missing volume is not zero volume"):
            evaluate_meme_momentum(
                closes=closes,
                volumes_usd=volumes,
                current_position_qty=0.0,
                avg_entry_price=0.0,
                available_cash_usd=1000.0,
            )


if __name__ == "__main__":
    unittest.main()
