#!/usr/bin/env python3
"""Read-only Solana meme-pool discovery and four-gate validator.

Queries DEX Screener token pair listings, GeckoTerminal 5m OHLCV with the
base mint explicitly selected, and Solana's public getTokenSupply RPC for
base-token precision. It never signs, submits, or sends a transaction.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from urllib.error import HTTPError

DEX = "https://api.dexscreener.com/latest/dex/tokens/"
GECKO = "https://api.geckoterminal.com/api/v2/networks/solana/pools/"
RPC = "https://api.mainnet-beta.solana.com"
SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
QUOTE_MINTS = {"SOL": SOL, "USDC": USDC}
TOKENS = {
    "PUMP": "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn",
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
    "POPCAT": "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr",
    "FARTCOIN": "9BB6NFEcjBCtnNLFko2FqVQBq8HHM13kCyYcdQbgpump",
    "TRUMP": "6p6xgHyF7AeE6TZkSmFsko444wqoP15icUSqi2jfGiPN",
    "PENGU": "2zMMhcVQEXDtdE6vsFS7S7D5oUodfJHE8vd1gnBouauv",
    "PNUT": "2qEHjDLDLbuBgRYvsxhc5D6uDWAivNFZGan56P1tpump",
    "MOODENG": "ED5nyyWEzpPPiWimP8vYm7sD7TD3LAt3Q3gRTWHzPJBY",
    "AI16Z": "HeLp6NuQkmYB4pYWo2zYs22mESHXPQYzXbB8n4V98jwC",
    "VIRTUAL": "3iQL8BFS2vE7mww4ehAqQHAsbmRNCrPxizWAT2Zfyr9y",
    "GOAT": "CzLSujWBLFsSjncfkh59rUFqvafWcY5tzedWJSuypump",
    "GIGA": "63LfDmNb3MQ8mw9MtZ2To9bEA2M71kZUUGq5tiJxcqj9",
    "SPX": "J3NKxxXZcnNiMjKw9hYb2K4LUxgwB6t1FtPtQVsv3KFr",
}
MIN_LIQ = 250_000.0
MIN_VOL = 500_000.0
MIN_CANDLES = 24
MAX_DIVERGENCE = 0.05
MAX_CANDLE_AGE = 900
MAX_BYTES = 4 * 1024 * 1024
USER_AGENT = "TMM-PaperPoolDiagnostic/1.0 (read-only)"


def get_json(url: str, params: dict | None = None) -> dict:
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}, method="GET")
    with build_opener().open(req, timeout=15) as response:
        if response.geturl() != url:
            raise RuntimeError("redirect refused")
        body = response.read(MAX_BYTES + 1)
    if not body or len(body) > MAX_BYTES:
        raise RuntimeError("empty or oversized provider response")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("JSON root is not an object")
    return data


def get_decimals(mint: str) -> int:
    body = json.dumps({"jsonrpc":"2.0","id":1,"method":"getTokenSupply","params":[mint]}).encode()
    req = Request(RPC, data=body, headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":USER_AGENT}, method="POST")
    with build_opener().open(req, timeout=15) as response:
        raw = response.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise RuntimeError("RPC response too large")
    payload = json.loads(raw.decode("utf-8"))
    value = payload.get("result", {}).get("value")
    decimals = value.get("decimals") if isinstance(value, dict) else None
    if isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 18:
        raise RuntimeError("invalid getTokenSupply decimals")
    return decimals


def evaluate_pool(pair: dict, symbol: str, mint: str, now_s: int) -> dict:
    address = pair.get("pairAddress")
    if not isinstance(address, str) or not address.strip():
        raise ValueError("missing pool address")
    dex = str(pair.get("dexId", "")).lower()
    base = pair.get("baseToken") or {}
    quote = pair.get("quoteToken") or {}
    if pair.get("chainId") != "solana" or dex not in {"raydium", "orca"}:
        raise ValueError("unsupported chain or DEX")
    if base.get("address") != mint or str(base.get("symbol", "")).upper() != symbol:
        raise ValueError("base mint/symbol mismatch")
    quote_symbol = str(quote.get("symbol", "")).upper()
    quote_mint = quote.get("address")
    if quote_symbol not in QUOTE_MINTS or quote_mint != QUOTE_MINTS[quote_symbol]:
        raise ValueError("quote symbol/mint is not the canonical SOL or USDC asset")
    liquidity = float((pair.get("liquidity") or {}).get("usd") or 0)
    volume = float((pair.get("volume") or {}).get("h24") or 0)
    mark = float(pair.get("priceUsd") or 0)
    if not all(math.isfinite(v) and v > 0 for v in (liquidity, mark)) or not math.isfinite(volume):
        raise ValueError("invalid DEX Screener metrics")
    if liquidity < MIN_LIQ or volume < MIN_VOL:
        raise ValueError("liquidity/volume threshold not met")

    payload = get_json(GECKO + address + "/ohlcv/minute", {
        "aggregate": 5, "limit": 60, "currency": "usd", "token": mint,
    })
    rows = ((payload.get("data") or {}).get("attributes") or {}).get("ohlcv_list")
    if not isinstance(rows, list):
        raise ValueError("GeckoTerminal OHLCV missing")
    rows = sorted((r for r in rows if isinstance(r, list) and len(r) >= 6), key=lambda r: int(r[0]))
    completed = [r for r in rows if int(r[0]) + 300 <= now_s]
    if len(completed) < MIN_CANDLES:
        raise ValueError(f"only {len(completed)} completed 5m candles")
    last = completed[-1]
    close_time = int(last[0]) + 300
    age = now_s - close_time
    if age < 0 or age > MAX_CANDLE_AGE:
        raise ValueError(f"latest completed candle age {age}s outside 0..{MAX_CANDLE_AGE}")
    close = float(last[4])
    if not math.isfinite(close) or close <= 0:
        raise ValueError("invalid GeckoTerminal close")
    divergence = abs(mark - close) / close
    if not math.isfinite(divergence) or divergence > MAX_DIVERGENCE:
        raise ValueError(f"price divergence {divergence:.6f} exceeds {MAX_DIVERGENCE:.2%}")
    decimals = get_decimals(mint)
    return {
        "symbol": symbol, "mint": mint, "listing": f"crypto:{dex}-spot:{symbol}-{quote_symbol}",
        "pool_address": address, "dex": dex, "base_symbol": symbol,
        "quote_symbol": quote_symbol, "quote_mint": quote_mint,
        "liquidity_usd": liquidity, "volume_24h_usd": volume,
        "dexscreener_mark_usd": mark, "geckoterminal_close_usd": close,
        "price_divergence_pct": divergence * 100,
        "completed_5m_candles": len(completed), "candle_age_seconds": age,
        "latest_completed_close_utc": datetime.fromtimestamp(close_time, timezone.utc).isoformat(),
        "base_decimals": decimals, "quantity_step": format(10 ** -decimals, ".18f").rstrip("0").rstrip("."),
        "gates": {"liquidity": True, "volume_24h": True, "completed_5m_candles": True, "price_divergence": True},
    }


def select_unique_pools(eligible: list[dict], limit: int = 3) -> list[dict]:
    """Select highest-ranked unique pool addresses without relaxing eligibility."""
    selected = []
    seen = set()
    for item in eligible:
        address = item.get("pool_address")
        if not isinstance(address, str) or not address.strip() or address in seen:
            continue
        selected.append(item)
        seen.add(address)
        if len(selected) >= limit:
            break
    return selected


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-config", default="data/solana_verified_pools.json")
    parser.add_argument("--template", default="config/solana_approved_pools.json")
    args = parser.parse_args()
    now_s = int(time.time())
    eligible, errors, scanned = [], [], 0
    for symbol, mint in TOKENS.items():
        try:
            payload = get_json(DEX + mint)
            pairs = payload.get("pairs")
            if not isinstance(pairs, list):
                raise RuntimeError("DEX Screener pairs missing")
            candidates = [p for p in pairs if isinstance(p, dict)
                          and p.get("chainId") == "solana"
                          and str(p.get("dexId", "")).lower() in {"raydium", "orca"}
                          and (p.get("baseToken") or {}).get("address") == mint]
            scanned += len(candidates)
            for pair in candidates:
                try:
                    result = evaluate_pool(pair, symbol, mint, now_s)
                    eligible.append(result)
                except Exception as exc:
                    errors.append({"symbol": symbol, "pool": pair.get("pairAddress"), "reason": str(exc)})
        except Exception as exc:
            errors.append({"symbol": symbol, "reason": str(exc)})
    eligible.sort(key=lambda x: (x["liquidity_usd"], x["volume_24h_usd"]), reverse=True)
    # Keep at most three fully verified pools; no thresholds are relaxed.
    selected = select_unique_pools(eligible, limit=3)
    template = json.loads(Path(args.template).read_text(encoding="utf-8"))
    pools = list(template.get("pools", []))
    existing_pool_addresses = {p.get("pool_address") for p in pools if isinstance(p, dict)}
    added = []
    for item in selected:
        if item["pool_address"] in existing_pool_addresses:
            continue
        added.append({
            "enabled": True, "m6_listing": item["listing"],
            "base_symbol": item["base_symbol"], "quote_symbol": item["quote_symbol"],
            "base_token_address": item["mint"], "quote_token_address": item["quote_mint"],
            "pool_address": item["pool_address"], "dex": item["dex"],
            "quantity_step": item["quantity_step"], "min_liquidity_usd": MIN_LIQ,
            "min_volume_24h_usd": MIN_VOL, "max_price_divergence_pct": "0.05",
            "allocation_fraction": 0.05, "stop_loss_pct": 0.08, "take_profit_pct": 0.18,
        })
    template["pools"] = pools + added
    target = Path(args.write_config)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(template, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"event":"POOL_SCAN_SUMMARY","tokens_scanned":len(TOKENS),
                      "supported_pairs_scanned":scanned,"eligible_pool_count":len(eligible),
                      "selected_for_paper":len(selected),"new_pools_added":len(added),"eligible_pools":eligible,
                      "selected_pools":selected,"rejected_or_unavailable_count":len(errors),
                      "rejections":errors[:100],"generated_config":str(target)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
