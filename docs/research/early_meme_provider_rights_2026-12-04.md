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



## Additional historical-data lead — SolArchive / Solana public archive

Research date: 5 December 2026. Documentation-only review; no data partition, index file, API endpoint, or Parquet object was requested or downloaded.

Sources reviewed:
- SolArchive website and stated dataset licence: https://solarchive.org/
- SolArchive dataset card and repository metadata: https://huggingface.co/datasets/solarchive/solarchive
- SolArchive README: https://huggingface.co/datasets/solarchive/solarchive/blob/main/README.md
- PyPI package maintainer metadata for the SolArchive SDK: https://pypi.org/project/solarchive/

### Rights and publisher signals

The SolArchive website states that its curated Parquet distribution, schemas and organization are licensed under CC BY 4.0; it explicitly says commercial, research and educational use, redistribution and adaptation are permitted with attribution to solarchive.org. The Hugging Face dataset metadata also declares `cc-by-4.0`. The website says files are freely downloadable without API keys, registration or usage limits and describes partition-level index files with checksums.

The Hugging Face repository shows one contributor, `leostera`, and a verified commit. PyPI lists `leostera` as a verified package maintainer and identifies the package author as Leandro Ostera. These are useful identity signals, but they do not independently prove that the same person controls the website, dataset compilation and all relevant licensing rights. The PyPI project links to a GitHub repository URL that returned 404 when checked through the GitHub connector; this does not prove wrongdoing, but leaves the public source-control trail unresolved.

### Data coverage and suitability

The Hugging Face README claims transaction, account and token coverage from October 2020 to present, daily transaction partitions, Parquet files and checksums. It describes raw transaction records with signatures, block timestamps/slots, fees, account changes, pre/post token balances and program logs.

The SolArchive website's historical-readiness table is materially less complete for transaction history: it marks transaction partitions available for October 2020 through March 2022, then shows accounts/tokens without transactions for April 2022 through October 2025, with transaction availability shown again for November and December 2025. The website also says the archive is updated daily but currently lags on-chain activity by about two weeks. This conflicts with the README's broad "complete history ... to present" claim and must be reconciled against immutable partition indexes before any coverage assertion.

The website describes a very large archive (over 700 TB overall and more than 4 TB for November 2025 alone); the Hugging Face dataset page categorizes its size as greater than 1 TB. This is not practical to mirror or process under the current strict $0/iPhone-only constraint. The records are raw transactions, not a ready-decoded, token-level DEX trade/candle dataset. Building a valid memecoin OOS corpus would still require program/event decoding, token/pool identity mapping, point-in-time reconstruction, and explicit treatment of missing partitions and late data.

### Assessment

**NOT ADMITTED for TMM research storage or backtesting at this time.** The declared CC BY 4.0 terms are a strong licensing lead, but the following blockers remain:

1. Publisher authority and the relationship between the website, Hugging Face account and dataset compilation are not independently authenticated.
2. The website coverage table conflicts with the Hugging Face README's full-history claim; transaction-partition completeness is not established.
3. No exact dataset revision, partition index, file bytes, checksum, schema revision or capture provenance was frozen or independently verified.
4. The stated roughly two-week update lag and incomplete transaction-coverage display do not establish a current, complete point-in-time window.
5. Raw transaction records are not decoded DEX trades; a separate, reviewed Solana program/event decoder and historical token/pool mapping would be required.
6. The archive's scale is incompatible with a full local mirror under the current $0/iPhone-only constraint. No storage, compute or bandwidth spending is authorized.

No data was downloaded, no endpoint or index was probed, and no trust root or provider key was added. This source may be reconsidered only after publisher authority, exact immutable revision, partition coverage, provenance, schema and feasible token-specific extraction are independently evidenced.

### Updated source-admission status

- DEX Screener persistent research retention: **NOT ADMITTED**.
- GeckoTerminal/CoinGecko persistent research retention: **NOT ADMITTED**.
- Slinky21 Pumpfun v2: **NOT ADMITTED**; declared CC BY 4.0, publisher authority and exact bytes unverified.
- SolArchive: **NOT ADMITTED**; declared CC BY 4.0, publisher/coverage provenance unresolved and dataset scale impractical.
- No point-in-time market dataset is currently admitted.


## Additional compact research lead — public Solana memecoin dataset (June 2026)

Source reviewed: https://github.com/ian05012/solana-memecoin-dataset

The public README describes a 20-day collection window (10–30 June 2026) focused on freshly graduated Pump.fun tokens and a GMGN trending board. It reports 44,460 token-detection snapshots, 9,500,565 wallet-level trades, 272,426 15-minute candles, 506,628 launch-to-detection sequence buckets, 11,817 wallet profiles and 15,493 wallet-funding edges. The main snapshot rows include capture timestamps, token/pool identity, holder and wallet tags, market metrics and forward-return labels. The README states that the candle file only covers each snapshot's label window (up to three days after detection), not full token history, and that the dataset needs 2 GB+ RAM for full trade-log loading.

### Rights and provenance review

The repository contains an MIT `LICENSE` file, and its README says the dataset and code are released under MIT. However, the README also states that the dataset itself was collected from GMGN and that the original collection pipeline mixed GMGN, DEX Screener, GeckoTerminal, Birdeye and Helius sources; wallet-funding data is attributed to Helius RPC history. The open-sourced scripts are described as a trimmed GMGN-only rewrite and do not reproduce the entire original mixed-source pipeline.

The GitHub repository history shows the initial dataset commit as unsigned; later README commits are marked verified by GitHub. A verified commit authenticates the commit signature, not the author's authority to sublicense upstream provider data or the exact provenance/licence of every Parquet record. The MIT software licence alone does not independently establish that upstream provider-derived data can be retained, reused or redistributed under the same terms.

### Data-quality and performance limits

- The sample spans only about 20 days and one market regime.
- The collector watches freshly graduated tokens and a trending board; the README explicitly acknowledges survivorship bias because tokens must survive long enough to be detected.
- Forward max-return labels are backfilled after detection and must never be used as contemporaneous features; the README explicitly warns of leakage.
- The README reports a roughly 11% 2x-within-24h rate in its sample but says this is elevated by survivorship bias.
- The README states the original project was shelved because live expected value was not positive enough. This is the publisher's own statement, not an independently reproduced performance result.
- Candle history is limited to each sample's forward label window, so it cannot independently provide a long chronological OOS history for all tokens.
- The full wallet-level trade file is stated to require 2 GB+ RAM; this is not suitable for the current iPhone-only, $0 local-compute environment without a verified small sample or remote compute that remains within budget.

### Assessment

**NOT ADMITTED for TMM research storage/backtesting.** It is a useful schema and leakage/bias reference, but upstream data rights, exact file bytes, provenance, timestamp integrity, sample-selection completeness and durable retention authority are not independently established. The dataset's MIT declaration does not by itself resolve rights in third-party API-derived fields. No data files were downloaded, no collection scripts were executed, and no provider endpoints were probed.

Reconsider only if the publisher supplies a clear source-by-source data-rights statement and an immutable data manifest, and if a small point-in-time subset can be independently checked for capture timestamps, forward-label separation, schema and integrity. Keep the dataset excluded from all performance claims until then.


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
