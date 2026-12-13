# TradingView PAPER alert bridge (V1)

This integration adds a TradingView Pine Script strategy and a fail-closed HTTP inbox. It is **not an execution broker** and does not connect to an exchange. Every accepted alert is stored as `PENDING_REVIEW`; no consumer, order placement, wallet access, or LIVE path is implemented.

## Components

- `tmm_paper_signal_v1.pine`: long-only EMA/RSI/volume signal template with configurable percentage stop-loss and take-profit (defaults: 1% stop, 2% target). Strategy Tester assumptions: 0.20% commission per side and 2 ticks slippage. These are placeholders, not verified venue costs or validated optimal settings.
- `receiver.py`: standard-library HTTP endpoint. Requires a server-side 32+ character secret and exact symbol allowlist; enforces timestamp freshness, schema, crypto-spot designation, BUY/EXIT-only actions, timeframe bounds, and duplicate event rejection.
- `test_receiver.py`: isolated standard-library tests; does not import TMM protected risk modules.

## Local isolated test

From repository root:

```sh
python -m unittest integrations.tradingview.test_receiver -v
```

## Receiver configuration

Run only behind an HTTPS reverse proxy or HTTPS hosting provider. TradingView webhooks require a publicly reachable HTTPS endpoint; do not expose this HTTP server directly to the internet.

Generate a random secret with at least 32 characters and set it only in the hosting provider's secret/environment settings:

- `TMM_TV_WEBHOOK_SECRET`: private shared secret, 32+ characters.
- `TMM_TV_ALLOWED_SYMBOLS`: comma-separated exact TradingView ticker IDs, for example `BINANCE:BTCUSDT`. Add only verified spot symbols.
- `TMM_TV_INBOX_DB`: persistent SQLite path (default `data/tradingview_inbox.sqlite3`).
- `PORT`: hosting platform port (default `8080`).

Start with `python -m integrations.tradingview.receiver`. Endpoint: `POST /webhook/tradingview`.

Do not put a real secret in Git, Pine source commits, screenshots, issue comments, or chat. In TradingView, add the script privately to a **spot** chart, set the same secret in the script input and server environment, then create an alert for **Order fills** with message exactly:

```
{{strategy.order.alert_message}}
```

Set the webhook URL to the HTTPS endpoint. Test with a low-risk symbol allowlist and confirm that accepted events appear as `PENDING_REVIEW` in the inbox. Never use a perpetual, futures, margin, or leveraged chart.

## Integration boundary and outstanding acceptance

The inbox is intentionally not wired to `M6PaperBridge`. A separate reviewed consumer must map a validated alert to a fresh market snapshot, construct a real M5 `StrategyDecision`, invoke the actual M6 risk evaluator, and record only M6-approved PAPER results. Do not create that consumer by bypassing M6 or by trusting the TradingView payload's price as an execution price.

Before use beyond isolated testing, verify HTTPS hosting, persistent storage, secret rotation, reverse-proxy request limits, venue ticker identity, actual venue fees/spread/slippage, alert delivery behavior, and exact-head CI. TradingView backtests alone do not establish out-of-sample profitability. LIVE trading remains disabled.
