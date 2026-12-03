"""Focused compatibility regression tests for the Solana meme strategy.

These tests exercise only M5 identity/strategy modules; they do not import M6 risk code.
"""
import unittest

from markets.identity import parse_listing
from markets.strategies.meme_momentum_s1 import SolanaMemeMomentumS1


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


if __name__ == "__main__":
    unittest.main()
