# Early Solana meme discovery — public-source rights assessment

Date: 4 December 2026
Scope: public documentation review only. No provider API requests, dataset downloads, account creation, keys, or paid services were used.

## Decision

**No reviewed source is admitted by this assessment for durable point-in-time research storage or redistribution.** Existing public-feed use in the production PAPER workflow is a separate, previously configured operational path; this document does not expand its retention rights or approve new persistent collection.

## DEX Screener

The published API Terms grant a limited, revocable licence and prohibit using the API Services to construct, enhance, or market a product or service whose primary purpose directly competes with DEX Screener. The same terms state that commercial and non-commercial use are possible subject to the restrictions, prohibit resale or redistribution of API Services, and state that users do not acquire ownership of the API data.

Source: https://docs.dexscreener.com/api/api-terms-and-conditions

**Assessment:** the free API is a possible source for narrowly scoped, current, read-only discovery, but the terms do not grant ownership of the underlying data. Whether TMM's proposed scanner/analytics use is within the non-competing permitted scope, and whether durable raw/derived research retention is permitted for this use, should be clarified before storing a point-in-time research dataset. Until then, do not persist DEX Screener responses, create a historical archive from them, or redistribute source-derived records.

## GeckoTerminal / CoinGecko API terms

GeckoTerminal's website terms incorporate its API Terms of Service. The linked CoinGecko API Terms state that permitted use depends on the selected plan, prohibit excessive or abusive requests, require prominent “Powered by CoinGecko” attribution, discourage caching/storage, and place specific conditions on any caching. They also restrict copying, storing, or deriving from API data except where expressly permitted. The terms provide for deletion of stored data on termination.

Sources:
- https://www.geckoterminal.com/terms-conditions
- https://www.coingecko.com/en/api_terms

**Assessment:** a free endpoint is not a durable research-data licence. The reviewed terms do not support admitting GeckoTerminal output into a long-lived historical backtest corpus or redistributing derived candidate intelligence without a clearly applicable permission. Keep it out of the new persistent discovery dataset unless written permission or an applicable plan expressly covers that use.

## Solana public RPC

Solana's official documentation publishes per-IP rate limits for public mainnet RPC and explicitly says public endpoints are not intended for production applications; it recommends dedicated/private RPC infrastructure for production.

Source: https://solana.com/developers/docs/references/clusters

**Assessment:** public RPC may support low-volume development and spot checks, but it is not a production-grade discovery/holder-data service and does not solve the full holder concentration, LP, and executable-exit evidence requirements. The public largest-token-accounts method limitation documented in the prior project assessment remains relevant; do not infer holder concentration from unavailable fields.

## Identity and trust-verification requirements

The offline contract now validates `token_mint`, `base_mint`, `pool_address`, and `quote_mint` as Solana public keys: each must use the base58 alphabet and decode to exactly 32 bytes. This is syntax/length validation only; it does not prove that an address exists, is a mint, belongs to the stated pool, or is controlled by the named provider.

The offline contract now computes `canonical_evidence_sha256` over every normalized snapshot field and requires the injected trust decision to return the exact matching `attested_evidence_sha256`. A digest mismatch blocks the candidate, so a trust result cannot be reused after changing the market identity, metrics, raw-response hash, parser version or timestamps. This is binding, not authentication: the digest alone is not a signature and does not establish trust.

Before any provider evidence is admitted, the future trusted verifier must cryptographically verify a signature over that digest using an independently pinned provider key, and separately validate the source-rights/retention evidence. It must reject replayed, expired, mismatched, unsigned, revoked, or unverifiable evidence. A boolean-returning fixture verifier is test-only and is not a production trust anchor.

## Implementation consequences

1. The new discovery contract requires an injected trusted verifier for provider signatures, source rights, and retention permission. A snapshot cannot authenticate itself by setting a boolean.
2. Raw response SHA-256, parser version, provider-attestation ID, source-rights evidence ID, pool-creation time, first-seen time, provider observation time, and local capture time are required evidence fields.
3. Unknown market cap stays unknown. Market cap is computed only from independently supplied circulating supply and price; FDV is reported separately and never substituted.
4. Missing holder, authority, liquidity, spread, price-impact, flow, or exit-capacity evidence cannot pass the research gate.
5. The module is offline and does not call providers, persist records, or create PAPER orders. A RESEARCH_READY result is a research-schema result only; paper eligibility is permanently false in this module.
6. A separate source-admission decision and independently verified provider trust anchor are required before any persistent collection or strategy backtest.

## Status

- Current public-source rights for persistent research storage: **NOT ADMITTED**.
- Production early-launch discovery: **NOT ENABLED**.
- Real-data strategy validation: **BLOCKED**.
- Profitability: **NOT ESTABLISHED**.
- TMM execution: **PAPER-only; LIVE disabled**.

## Additional historical-data lead — Slinky21 Pumpfun v2

A newly surfaced Hugging Face dataset card declares CC BY 4.0 and states that local retention of unmodified files is permitted for research reproducibility, backtesting and auditing. It reports approximately 2.447 billion rows and 363 GB, with an asserted first-party Solana RPC/Geyser ingestion path and an `ingested_at` timestamp. The card also claims commercial and non-commercial local analysis/modeling are permitted.

Source: https://huggingface.co/datasets/Slinky21/Pumpfun_v2_dataset

**Assessment:** this is the strongest newly found rights-declared historical candidate, but it is **not admitted**. The publisher's identity, authority to license the compilation, signing-key authenticity, actual file bytes/hashes, capture-time semantics and completeness have not been independently verified. The full archive is not feasible for the strict $0/iPhone workflow. No data was downloaded. A small, precisely identified free sample may be assessed separately only after its exact size, revision, license scope, schema and integrity manifest are verified. No trust anchor should be added based only on the dataset card.



## Additional historical-data leads reviewed — 11 December 2026

This is a documentation-only public-source review. No dataset files, samples, manifests, or API endpoints were downloaded or probed. No accounts, credentials, payments, or trust roots were used.

### Zinteck/MELT — relevant memecoin behavioral traces, non-commercial license

Dataset: https://huggingface.co/datasets/Zinteck/MELT

The dataset card describes 41,470 Pump.fun launches, more than 200 million parsed on-chain transactions, six configurations, approximately 221,984,351 total rows and 25.5 GB. It includes pre-migration and first-hour post-migration transaction traces, coordinated-behavior/bundle records, 122 engineered features and risk labels. The card states that features are computed from pre-migration data to avoid label leakage. The declared license is CC BY-NC 4.0, and the card describes the work as research/non-commercial. It says the accompanying paper is under review and does not yet provide normal publication citation details.

**Assessment: NOT ADMITTED.** The non-commercial restriction is not sufficient for an unresolved trading-bot project whose future use/commercial status has not been formally constrained to non-commercial research. The dataset is also 25.5 GB, impractical for the strict $0/iPhone workflow. Publisher authority, underlying source rights, exact revision/file hashes, capture provenance, label construction and coverage completeness have not been independently established. The public dataset card is not an independent license grant from every upstream source. No data was downloaded.

### The Glitch List — SOL/USDT OHLCV, not memecoin-token history

Dataset card: https://huggingface.co/datasets/jalvart/solana-ohlcv-pack-free-sample
Publisher page: https://theglitchlist.com/solana-data/

The card advertises a free 6.5-year SOL/USDT OHLCV pack across six timeframes, built from tick-level trades, with a Hugging Face preview reporting about 4.02 million rows and timestamps spanning August 2020 through July 2026. The card's license field is `other`; its stated terms allow personal research and trading-bot development but prohibit commercial redistribution, resale and public API deployment. The publisher page independently describes the free SOL/USDT data pack.

**Assessment: NOT ADMITTED.** This is SOL/USDT market context, not individual Solana memecoin/DEX-pool history, so it cannot validate token-level launch, liquidity, holder or exit signals. The precise authoritative license text, publisher authority, exact data revision, file hashes and source-level audit evidence have not been independently verified. It may be a future SOL-regime benchmark only if the license is confirmed to cover the intended use. No sample or dataset file was downloaded.

### Kamat — Hour-Aware Adaptive Risk Management companion dataset, benchmark only

Zenodo record: https://zenodo.org/records/20043302
Later companion bundle: https://zenodo.org/records/23017853
Related preprint: https://arxiv.org/abs/2606.08232

The Zenodo record describes a CC BY 4.0 companion dataset containing 190 closed paper-trades over a 15-day observation window and 4,874 post-rejection price samples, plus two days of scanner logs. Four CSV files and a SHA-256 checksum file are listed. A later companion bundle describes the same core observations and a reproduction script.

**Assessment: NOT ADMITTED as a general market-history or strategy-training dataset.** It is a small, system-specific paper-trade/rejection-outcome sample, not a point-in-time universe of token candles and DEX events. It may be assessed separately as a public methodology/evaluator benchmark after exact file hashes, schema, provenance and the current version's rights are checked. The author's reported trading results are not independent evidence of profitability for TMM. No files were downloaded.

### Comparative decision

| Lead | Declared access/license | Useful scope | Current decision |
|---|---|---|---|
| Zinteck/MELT | Free access; CC BY-NC 4.0 | Pump.fun launch behavior and transaction/bundle traces | NOT ADMITTED — non-commercial restriction and provenance/size blockers |
| The Glitch List | Free access; `other` / personal research and trading-bot development terms | SOL/USDT market regime only | NOT ADMITTED — not memecoin-token history; rights/provenance incomplete |
| Kamat companion data | Public Zenodo record; CC BY 4.0 | Small paper-trade and rejection-outcome benchmark | NOT ADMITTED as market history; possible benchmark-only assessment |

No lead above changes the project's current data-admission decision. The trusted source verifier must still authenticate provider identity, exact bytes and point-in-time capture, and independently validate durable rights and retention scope before any dataset is admitted.
