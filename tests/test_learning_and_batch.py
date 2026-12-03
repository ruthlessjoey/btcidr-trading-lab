from __future__ import annotations

import json
from datetime import datetime, timezone

from markets.learning.adaptive_scorer import AdaptiveScorer
from markets.paper.sqlite_ledger import SqlitePaperLedger
from markets.providers.solana_dex_feed import SolanaDexFeed


def _pool(address, listing, dex, base, quote):
    return {
        "pool_address":address,"m6_listing":listing,"dex":dex,
        "base_token_address":base,"quote_token_address":quote,
        "min_liquidity_usd":250000,"min_volume_24h_usd":500000,
    }


def test_dex_screener_batches_approved_pairs_in_single_request(monkeypatch):
    feed = SolanaDexFeed()
    calls = []
    pools = [
        _pool("pool-a","crypto:orca-spot:PUMP-SOL","orca","mint-a","sol"),
        _pool("pool-b","crypto:raydium-spot:WIF-SOL","raydium","mint-b","sol"),
    ]
    payload = {"pairs":[
        {"pairAddress":"pool-b","chainId":"solana","dexId":"raydium",
         "baseToken":{"address":"mint-b"},"quoteToken":{"address":"sol"},
         "priceUsd":"2","liquidity":{"usd":"600000"},"volume":{"h24":"700000"}},
        {"pairAddress":"pool-a","chainId":"solana","dexId":"orca",
         "baseToken":{"address":"mint-a"},"quoteToken":{"address":"sol"},
         "priceUsd":"1","liquidity":{"usd":"500000"},"volume":{"h24":"800000"}},
    ]}
    monkeypatch.setattr(feed,"_get_json",lambda url: calls.append(url) or payload)
    result = feed.fetch_pool_metrics_batch(pools)
    assert len(calls) == 1
    assert calls[0].endswith("/pool-a,pool-b")
    assert set(result) == {"pool-a","pool-b"}
    assert result["pool-a"].eligibility_reasons == ()
    feed.close()


def test_learning_persists_entry_context_and_updates_only_on_realized_close(tmp_path):
    ledger = SqlitePaperLedger(str(tmp_path/"learning.db"),"1000")
    scorer = AdaptiveScorer(ledger)
    try:
        before = scorer.thresholds()
        assert before["posterior_win_probability"] == 0.5
        context = scorer.context(volume_ratio=2.4,atr_fraction=0.012,
                                 divergence_fraction=0.003,utc_hour=13)
        scorer.record_proposal("buy-proposal","crypto:orca-spot:PUMP-SOL",context)
        row = ledger.conn.execute("SELECT context_json FROM learning_proposals WHERE proposal_id='buy-proposal'").fetchone()
        assert json.loads(row["context_json"])["volume_bucket"] == "surge"
        assert ledger.get_learning_state()["wins"] == 0
        ledger._learn_closed_trade("buy-proposal", __import__("decimal").Decimal("2.50"))
        updated = scorer.thresholds(context)
        assert ledger.get_learning_state()["wins"] == 1
        assert updated["posterior_win_probability"] > 0.5
        assert updated["weights"]["volume_bucket"]["surge"]["alpha"] == 2.0
        assert 1.35 <= updated["volume_surge_threshold"] <= 2.25
    finally:
        ledger.close()
