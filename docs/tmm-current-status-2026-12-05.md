# Twin Money Maker — current engineering status

**Checked:** 5 December 2026  
**Repository:** \`ruthlessjoey/btcidr-trading-lab\`  
**Default-branch snapshot:** \`main\` at \`de806228940bedc0abffd6936c7211cd9ac5b3f6\`

## Executive status

- Whole-project completion: **UNRATED**. Proposed requirement weights are not owner-approved and this addendum does not create a completion percentage.
- Verified profitability / high win rate: **NOT ESTABLISHED**. No admitted point-in-time dataset or real out-of-sample strategy performance is available from the research changes documented here.
- 10×–100× overnight returns: **NOT A validated system objective or forecast**. Nothing in the evidence establishes such returns.
- Operating boundary: spot-only, long-only, PAPER-only. LIVE remains disabled. No real-money activity, wallet/signing, account credentials, orders, withdrawals or funding.
- The automatic 15-minute PAPER schedule and push triggers were paused by owner authorization in main commit \`de806228940bedc0abffd6936c7211cd9ac5b3f6\`. Manual \`workflow_dispatch\` remains available; this pause did not change the PAPER execution code.

## Early Solana discovery and multi-strategy allocator — PR #272

URL: https://github.com/ruthlessjoey/btcidr-trading-lab/pull/272

- State: open, unmerged, non-draft.
- Head: \`95a744fcd6143d8dee98e21fc6f948ba64e8c97c\`.
- Branch: \`research/early-meme-discovery-snapshot-20261204\`.
- Current base comparison: 34 commits ahead and 1 behind \`main\`; the behind commit is the automatic PAPER schedule pause. Recheck the comparison and integrate the current base normally before any future merge consideration.
- Exact-head offline workflow run #46: https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/47317371766
- Verified on Python 3.11.18 and 3.13.18: 29 discovery tests + 15 allocator tests = **44/44 per runtime**; both modules compiled successfully.
- Adds a fail-closed offline candidate evidence contract and deterministic portfolio-sizing proposals for six strategy families. No provider, data persistence, signal generation, production runner or M6 integration is present.
- Solana addresses are format/length checked; that is not proof of chain account ownership or pool relationships. The normalized snapshot digest binds fields but is not a signature.
- No production provider verifier, pinned provider trust key, source-rights registry or admitted durable historical-data source exists. Candidate snapshots cannot become PAPER eligible; \`paper_eligible=false\` is hard-coded.

Independent review:
- Reviewer \`abigaillair05-bit\` is requested.
- A prior APPROVED review applies to an older head, not this exact head. The latest review entry on this head is a COMMENT, so fresh independent approval remains pending.
- Do not merge without current independent review and separate authorization.

## Walk-forward evaluator — PR #273

URL: https://github.com/ruthlessjoey/btcidr-trading-lab/pull/273

- State: open, unmerged, non-draft; reviewer requested.
- Head: \`957a5728e731a707ae575b33705de771581009e5\`.
- Branch: \`research/walk-forward-evaluation-20261205\`.
- Stacked on PR #272's exact head; five commits ahead and zero behind its base.
- Exact-head push run #49: https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/47454849245
- Exact-head PR run #50: https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/47454854663
- Both runs passed on Python 3.11 and 3.13: 29 discovery + 15 allocator + 17 walk-forward tests = **61/61 per runtime** (122 successful test executions total), plus compilation.
- The evaluator deducts explicit fees, spread, slippage and market impact from caller-supplied completed trades; checks OOS chronology and an embargo; gates every fold independently; requires configured regime coverage; and reports expectancy, win rate, profit factor, worst loss and serial-trade drawdown.
- The evaluator is not a signal generator or concurrent portfolio simulator. Its drawdown is for one serial non-overlapping trade stream, not concurrent positions.
- Hashes and rights IDs are supplied references only. The module does not authenticate signatures, re-hash dataset bytes, validate licences, or independently verify regime labels.
- Tests use synthetic fixtures to validate mechanics only; they are not performance results. \`paper_eligible=false\` and \`execution_authorized=false\` remain hard-coded.
- Initial run #47 failed before tests because the workflow matrix expression was accidentally escaped. The YAML was corrected, then both #49 and #50 passed. The initial failed run is preserved in the evidence history; it is not counted as a successful test.

## Data rights and real-performance blocker

The 4 December rights assessment did not admit DEX Screener, GeckoTerminal/CoinGecko, or public Solana RPC for durable point-in-time research storage. The Slinky21 Pumpfun v2 dataset lead remains unadmitted pending independent publisher/license verification, exact bytes/revision/hash checks and capture-time/completeness validation; no download was made. No data source is currently approved for persistent historical research by this status update.

Until data rights, point-in-time completeness, source authenticity, delisted/failed-token coverage and reproducible hashes are independently established, no empirical profitability claim can be made. The walk-forward evaluator accepts supplied records but does not create or authenticate the dataset.

## Tracker reconciliation and next gates

- Earlier tracker PR #73 is open/draft but stale: comparing its branch with current \`main\` yields 50 commits ahead and 93 behind. It is not a current clean snapshot; retain it as historical material pending a clean reconciliation.
- PR #65 is an earlier superseded tracker. Do not treat it as current.
- Next safe engineering gates:
  1. Obtain fresh independent reviews for PRs #272 and #273.
  2. Synchronize/reconcile PR #272 with current \`main\` without force-push or destructive history changes, then rerun exact-head CI.
  3. Obtain an admitted point-in-time dataset with explicit durable research rights and verified provenance before any real backtest.
  4. Add preregistered strategy-specific entry/exit hypotheses, realistic execution assumptions, sample-size and multiple-testing controls, survivorship/delisting controls, and untouched holdouts. Do not optimize repeatedly against the holdout.
  5. Independently review any future production/M6/PAPER integration. No current PR authorizes such integration.

No PR was merged by this addendum. No protected path was accessed, changed, imported or executed. No live provider request, data download, trading action or account operation was performed.
