# B3 Market dbt project

_powered by dbt v2_

This project transforms B3 COTAHIST bronze records into queryable market-data
models. The bronze source remains lossless; silver models apply documented
fixed-width parsing semantics without deduplicating overlapping source files.

To get started:
1. Set up the `b3_market` profile in `~/.dbt/profiles.yml`. Set the target database to `B3_MARKET` for production or
   `B3_MARKET_STAGING` for staging. Its role must be able to select from
   that database’s `BRONZE` schema and create tables in `SILVER` and `GOLD`.
2. Run `dbt build`. This loads the canonical peer-group seed in BRONZE, then
   materializes the SILVER peer-group mapping, parsed facts, dimensions, and
   Gold technical indicators.

`fct_cotahist_daily_bar` is incremental at the retained source-line grain.
Normal builds read bronze lines
loaded since 24 hours before the target's newest `loaded_at_utc` value, then
merge them by `source_line_key`, so retries do not create duplicates. Run the
following after a parsing-logic change that must be applied to historical rows:

```bash
dbt build --select fct_cotahist_daily_bar+ --full-refresh
```

`dim_asset` has one latest-state row per fact ticker. It selects issuer and
security attributes by `loaded_at_utc`, breaking ties with `source_line_key`,
and adds the project-owned manual peer-group mapping. The BRONZE seed contains
the canonical tickers only; SILVER derives each fractional `F` ticker with the
same peer group. Instruments outside the curated 20-equity universe and
`BOVA11` (including their fractional forms) have a null `peer_group`.

The target database’s `BRONZE.COTAHIST_LINE` source must exist before building models.

## Technical indicators

`fct_price_technical_indicator` exposes daily high, low, and close prices plus
close-price EMA-9, EMA-21, WMA-50, and WMA-200 directly from
`fct_cotahist_daily_bar`. The high and low support range-, breakout-, and
stop-based analysis; moving-average values are null until their full window is
available. EMA uses a full-window SMA seed and the standard alpha of
`2 / (period + 1)`. Silver retains raw source-line duplicates, while this mart
selects the most recently loaded line for each ticker and trade date.

Run a full refresh when initially creating the indicator mart, so it retains
every available daily bar from each ticker's first source date. Later
incremental runs recalculate and replace only each ticker's trailing 200
output bars; older rows remain in the target. Its EMA inputs include more than
five periods of context, so run a full refresh after source corrections older
than that trailing scope. All indicators use unadjusted COTAHIST close prices,
so corporate actions can create discontinuities.

Run the focused build, data tests, and macro-level SQL unit tests with:

```bash
dbt build --select fct_price_technical_indicator --full-refresh
dbt test --select fct_price_technical_indicator tag:technical_indicators
```
