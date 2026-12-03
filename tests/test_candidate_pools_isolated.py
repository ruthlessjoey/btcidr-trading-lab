"""Isolated tests for the public-data Solana candidate scanner.

Imports only scripts.check_candidate_pools (stdlib dependencies); does not
import runner, risk, validator, report, or any protected trading module.
"""
import importlib.util
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_candidate_pools.py"
SPEC = importlib.util.spec_from_file_location("candidate_pool_scanner", SCRIPT)
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


def pair(quote_symbol="SOL", quote_mint=None):
    return {
        "chainId": "solana",
        "dexId": "raydium",
        "pairAddress": "Pool111",
        "baseToken": {"address": scanner.TOKENS["PUMP"], "symbol": "PUMP"},
        "quoteToken": {
            "address": quote_mint or scanner.QUOTE_MINTS[quote_symbol],
            "symbol": quote_symbol,
        },
        "liquidity": {"usd": 300000},
        "volume": {"h24": 600000},
        "priceUsd": "0.0025",
    }


def candles():
    # 30 completed 5-minute candles, newest completed close 60 seconds old.
    now = 1_800_000_000
    latest_open = (now // 300) * 300 - 300
    return [[latest_open - i * 300, 1, 1, 1, 0.0025, 100] for i in range(30)], now


def test_rejects_noncanonical_quote_mint_before_provider_calls():
    bad = pair(quote_symbol="USDC", quote_mint=scanner.SOL)
    with patch.object(scanner, "get_json") as get_json:
        try:
            scanner.evaluate_pool(bad, "PUMP", scanner.TOKENS["PUMP"], 1_800_000_000)
        except ValueError as exc:
            assert "canonical" in str(exc)
        else:
            raise AssertionError("noncanonical quote mint accepted")
        get_json.assert_not_called()


def test_gecko_request_pins_base_token_and_rpc_decimals_are_verified():
    rows, now = candles()
    responses = []
    def fake_get_json(url, params=None):
        responses.append((url, params))
        return {"data": {"attributes": {"ohlcv_list": rows}}}

    with patch.object(scanner, "get_json", side_effect=fake_get_json), \
         patch.object(scanner, "get_decimals", return_value=6) as decimals:
        result = scanner.evaluate_pool(pair(), "PUMP", scanner.TOKENS["PUMP"], now)

    assert responses[0][1]["token"] == scanner.TOKENS["PUMP"]
    assert responses[0][1]["aggregate"] == 5
    decimals.assert_called_once_with(scanner.TOKENS["PUMP"])
    assert result["base_decimals"] == 6
    assert result["gates"]["liquidity"] and result["gates"]["volume_24h"]


def test_liquidity_threshold_is_not_relaxed():
    p = pair()
    p["liquidity"]["usd"] = scanner.MIN_LIQ - 0.01
    with patch.object(scanner, "get_json") as get_json:
        try:
            scanner.evaluate_pool(p, "PUMP", scanner.TOKENS["PUMP"], 1_800_000_000)
        except ValueError as exc:
            assert "threshold" in str(exc)
        else:
            raise AssertionError("below-threshold liquidity accepted")
        get_json.assert_not_called()


def test_volume_threshold_is_not_relaxed():
    p = pair()
    p["volume"]["h24"] = scanner.MIN_VOL - 0.01
    with patch.object(scanner, "get_json") as get_json:
        try:
            scanner.evaluate_pool(p, "PUMP", scanner.TOKENS["PUMP"], 1_800_000_000)
        except ValueError as exc:
            assert "threshold" in str(exc)
        else:
            raise AssertionError("below-threshold volume accepted")
        get_json.assert_not_called()


def test_token_universe_contains_all_fourteen_requested_symbols():
    assert set(scanner.TOKENS) == {
        "PUMP", "BONK", "WIF", "POPCAT", "FARTCOIN", "TRUMP", "PENGU",
        "PNUT", "MOODENG", "AI16Z", "VIRTUAL", "GOAT", "GIGA", "SPX",
    }
    assert scanner.MIN_LIQ == 250_000
    assert scanner.MIN_VOL == 500_000
    assert scanner.MAX_DIVERGENCE == 0.05
    assert scanner.MAX_CANDLE_AGE == 900
    assert scanner.MIN_CANDLES == 24


def test_rejects_price_divergence_above_five_percent():
    rows, now = candles()
    p = pair()
    p["priceUsd"] = "0.0027"
    with patch.object(scanner, "get_json", return_value={"data": {"attributes": {"ohlcv_list": rows}}}), \
         patch.object(scanner, "get_decimals") as decimals:
        try:
            scanner.evaluate_pool(p, "PUMP", scanner.TOKENS["PUMP"], now)
        except ValueError as exc:
            assert "divergence" in str(exc)
        else:
            raise AssertionError("price divergence above 5% accepted")
        decimals.assert_not_called()


def test_rejects_stale_completed_candle_above_900_seconds():
    now = 1_800_000_000
    latest_open = (now // 300) * 300 - 1500
    rows = [[latest_open - i * 300, 1, 1, 1, 0.0025, 100] for i in range(30)]
    with patch.object(scanner, "get_json", return_value={"data": {"attributes": {"ohlcv_list": rows}}}), \
         patch.object(scanner, "get_decimals", return_value=6) as decimals:
        try:
            scanner.evaluate_pool(pair(), "PUMP", scanner.TOKENS["PUMP"], now)
        except ValueError as exc:
            assert "candle age" in str(exc)
        else:
            raise AssertionError("stale candle accepted")
        decimals.assert_not_called()


def test_rejects_fewer_than_twenty_four_completed_candles():
    now = 1_800_000_000
    latest_open = (now // 300) * 300 - 300
    rows = [[latest_open - i * 300, 1, 1, 1, 0.0025, 100] for i in range(23)]
    with patch.object(scanner, "get_json", return_value={"data": {"attributes": {"ohlcv_list": rows}}}), \
         patch.object(scanner, "get_decimals") as decimals:
        try:
            scanner.evaluate_pool(pair(), "PUMP", scanner.TOKENS["PUMP"], now)
        except ValueError as exc:
            assert "completed 5m candles" in str(exc)
        else:
            raise AssertionError("insufficient candle history accepted")
        decimals.assert_not_called()


def test_rejects_invalid_rpc_decimals():
    rows, now = candles()
    with patch.object(scanner, "get_json", return_value={"data": {"attributes": {"ohlcv_list": rows}}}), \
         patch.object(scanner, "get_decimals", side_effect=RuntimeError("invalid getTokenSupply decimals")):
        try:
            scanner.evaluate_pool(pair(), "PUMP", scanner.TOKENS["PUMP"], now)
        except RuntimeError as exc:
            assert "decimals" in str(exc)
        else:
            raise AssertionError("invalid RPC decimals accepted")


def test_rejects_missing_pool_address_before_provider_calls():
    p = pair()
    p["pairAddress"] = " "
    with patch.object(scanner, "get_json") as get_json:
        try:
            scanner.evaluate_pool(p, "PUMP", scanner.TOKENS["PUMP"], 1_800_000_000)
        except ValueError as exc:
            assert "pool address" in str(exc)
        else:
            raise AssertionError("missing pool address accepted")
        get_json.assert_not_called()


def test_selected_pool_candidates_are_deduplicated():
    eligible = [
        {"pool_address": "pool-a", "liquidity_usd": 900000, "volume_24h_usd": 900000},
        {"pool_address": "pool-a", "liquidity_usd": 800000, "volume_24h_usd": 800000},
        {"pool_address": "pool-b", "liquidity_usd": 700000, "volume_24h_usd": 700000},
        {"pool_address": "pool-c", "liquidity_usd": 600000, "volume_24h_usd": 600000},
        {"pool_address": "pool-d", "liquidity_usd": 500000, "volume_24h_usd": 500000},
    ]
    eligible.sort(key=lambda x: (x["liquidity_usd"], x["volume_24h_usd"]), reverse=True)
    selected = scanner.select_unique_pools(eligible, limit=3)
    assert [x["pool_address"] for x in selected] == ["pool-a", "pool-b", "pool-c"]


def test_unique_pool_selection_skips_blank_addresses():
    eligible = [
        {"pool_address": ""},
        {"pool_address": "pool-a"},
        {"pool_address": "pool-a"},
        {"pool_address": "pool-b"},
    ]
    selected = scanner.select_unique_pools(eligible, limit=3)
    assert [x["pool_address"] for x in selected] == ["pool-a", "pool-b"]
