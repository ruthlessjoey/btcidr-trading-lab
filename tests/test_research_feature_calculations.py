import unittest
from decimal import Decimal, localcontext
from hashlib import sha256

from markets.candles import Candle
from markets.research.feature_calculations import (
    FEATURE_CATALOG,
    FeatureCalculationError,
    calculate_feature,
    calculate_features,
)


def candle(index, open_, high, low, close, volume=100):
    return Candle(index * 60, open_, high, low, close, volume)


class FeatureCalculationTests(unittest.TestCase):
    def test_catalog_is_explicit(self):
        self.assertEqual(
            set(FEATURE_CATALOG),
            {
                "close_return_bps_1",
                "sma_gap_bps_20",
                "volume_ratio_bps_20",
                "atr_bps_14",
                "realized_volatility_bps_20",
                "candle_body_bps_1",
                "close_location_bps_1",
            },
        )
        self.assertTrue(all(item.unit for item in FEATURE_CATALOG.values()))
        with self.assertRaises(TypeError):
            FEATURE_CATALOG["unreviewed_feature"] = FEATURE_CATALOG["close_return_bps_1"]

    def test_close_return_uses_latest_two_closes(self):
        result = calculate_feature(
            [candle(1, 100, 101, 99, 100), candle(2, 100, 102, 100, 101)],
            "close_return_bps_1",
        )
        self.assertEqual(result.value, Decimal("100"))
        self.assertEqual(result.unit, "bps")
        self.assertEqual(result.observations, 2)
        self.assertEqual(result.basis_open_time_s, 120)
        self.assertEqual(result.basis_candle_sha256, sha256(rows[-1].to_json().encode("utf-8")).hexdigest())

    def test_sma_gap_uses_exactly_latest_twenty_closes(self):
        rows = [candle(i, 100, 101, 99, 100) for i in range(1, 21)]
        rows.append(candle(21, 100, 102, 100, 101))
        result = calculate_feature(rows, "sma_gap_bps_20")
        with localcontext() as context:
            context.prec = 40
            expected = (Decimal("101") / Decimal("100.05") - 1) * Decimal("10000")
        self.assertEqual(result.value, expected)
        self.assertEqual(result.observations, 20)

    def test_decimal_result_is_independent_of_caller_context(self):
        rows = [candle(i, 100, 101, 99, 100) for i in range(1, 20)]
        rows.append(candle(20, 100, 102, 100, 101))
        expected = calculate_feature(rows, "sma_gap_bps_20").value
        with localcontext() as context:
            context.prec = 6
            actual = calculate_feature(rows, "sma_gap_bps_20").value
        self.assertEqual(actual, expected)

    def test_volume_ratio_compares_latest_to_prior_twenty(self):
        rows = [candle(i, 100, 101, 99, 100, 100) for i in range(1, 22)]
        rows[-1] = candle(21, 100, 101, 99, 100, 200)
        result = calculate_feature(rows, "volume_ratio_bps_20")
        self.assertEqual(result.value, Decimal("20000"))

    def test_volume_ratio_rejects_missing_volume(self):
        rows = [candle(i, 100, 101, 99, 100, 100) for i in range(1, 22)]
        rows[-2] = candle(20, 100, 101, 99, 100, None)
        with self.assertRaises(FeatureCalculationError):
            calculate_feature(rows, "volume_ratio_bps_20")

    def test_atr_is_mean_true_range_scaled_by_latest_close(self):
        rows = [candle(i, 100, 101, 99, 100) for i in range(1, 16)]
        result = calculate_feature(rows, "atr_bps_14")
        self.assertEqual(result.value, Decimal("200"))

    def test_realized_volatility_is_zero_for_constant_closes(self):
        rows = [candle(i, 100, 101, 99, 100) for i in range(1, 22)]
        result = calculate_feature(rows, "realized_volatility_bps_20")
        self.assertEqual(result.value, Decimal("0"))

    def test_candle_body_and_close_location(self):
        row = [candle(1, 100, 110, 90, 105)]
        body = calculate_feature(row, "candle_body_bps_1")
        location = calculate_feature(row, "close_location_bps_1")
        self.assertEqual(body.value, Decimal("500"))
        self.assertEqual(location.value, Decimal("7500"))

    def test_zero_range_close_location_is_rejected(self):
        with self.assertRaises(FeatureCalculationError):
            calculate_feature([candle(1, 100, 100, 100, 100)], "close_location_bps_1")

    def test_insufficient_history_is_rejected(self):
        with self.assertRaises(FeatureCalculationError):
            calculate_feature([candle(1, 100, 101, 99, 100)], "close_return_bps_1")

    def test_nonuniform_candle_spacing_is_rejected(self):
        rows = [candle(i, 100, 101, 99, 100) for i in range(1, 20)]
        rows.append(Candle(19 * 60 + 1, 100, 101, 99, 100, 100))
        with self.assertRaises(FeatureCalculationError):
            calculate_feature(rows, "sma_gap_bps_20")

    def test_duplicate_or_unknown_feature_ids_are_rejected(self):
        rows = [candle(1, 100, 101, 99, 100), candle(2, 100, 102, 100, 101)]
        with self.assertRaises(FeatureCalculationError):
            calculate_features(rows, ["close_return_bps_1", "close_return_bps_1"])
        with self.assertRaises(FeatureCalculationError):
            calculate_feature(rows, "invented_feature")

    def test_multi_feature_order_is_stable(self):
        rows = [candle(1, 100, 101, 99, 100), candle(2, 100, 102, 100, 101)]
        results = calculate_features(rows, ["candle_body_bps_1", "close_return_bps_1"])
        self.assertEqual(
            tuple(item.feature_id for item in results),
            ("candle_body_bps_1", "close_return_bps_1"),
        )


if __name__ == "__main__":
    unittest.main()
