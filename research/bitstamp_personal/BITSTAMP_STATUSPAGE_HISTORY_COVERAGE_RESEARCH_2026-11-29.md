# Bitstamp Statuspage historical coverage limitation — 29 November 2026

## Evidence inspected

- Bitstamp's public status endpoint was previously inspected at `https://status.bitstamp.net/api/v2/incidents.json`. The normalized response capture in `evidence/source_captures/bitstamp_statuspage_market_incidents.json` records 50 incident objects, with the oldest returned incident at 2024-03-02T20:07:58.574Z and the newest at 2026-11-04T20:19:48.357Z. This is an observed response snapshot, not a provider guarantee about retention or pagination.
- Atlassian's official Statuspage API documentation describes its generic `/api/v2/incidents.json` endpoint as returning the 50 most recent incidents, including unresolved, resolved and postmortem incidents: https://status.atlassian.com/api (section “Incidents” → “All incidents”). This is generic Statuspage documentation for Atlassian's page, not Bitstamp-specific contractual documentation.
- The Bitstamp status endpoint's observed 50-record response is consistent with that generic behavior. The Atlassian documentation does not establish whether Bitstamp has a separate private archive, undocumented support endpoint, or bespoke historical export.

## Research-window impact

The frozen research window begins 2024-01-01. The oldest incident in the observed 50-record response is 2024-03-02, so the response does not cover the first two months of the window. It also cannot prove that every status-changing incident between the oldest and newest returned records is included. There is no evidence in this response of pagination, date-range filtering, or a full per-market historical state export.

The five selected exchange-wide halts/no-matching periods recorded in the existing capture are positive evidence of specific interruptions. The lack of other incidents in the 50-record response is not evidence that the markets were continuously operational.

## Required disposition

- Do not infer Enabled/Enabled/Enabled states for unreported intervals.
- Do not build a continuous status timeline by interpolating between the first and last incidents.
- Keep all seven market status ledgers INCOMPLETE and NOT VERIFIED.
- Request an authoritative full historical per-market order-entry, matching and instant/market-order status export from Bitstamp or another provider-authorized source, covering the full exact market interval.
- Obtain written data-rights clarification separately; status history availability does not grant rights to retain OHLC market data.

## Source distinction

The Statuspage capture is an official-source snapshot of reported incidents. The generic Atlassian API documentation is contextual API behavior research only; it is not treated as Bitstamp-specific source evidence and is not added to the accepted evidence manifest.

No market OHLC request, API probe, account access, dataset build or trading action was performed for this note.
