# B3 Market dbt project

_powered by dbt v2_

This project transforms B3 COTAHIST bronze records into queryable market-data
models. The bronze source remains lossless; silver models apply documented
fixed-width parsing semantics without deduplicating overlapping source files.

To get started:
1. Set up the `b3_market` profile in `~/.dbt/profiles.yml`. Its target should
   build to `B3_MARKET.SILVER`, with a role that can select from
   `B3_MARKET.BRONZE` and create tables in both `B3_MARKET.BRONZE` and
   `B3_MARKET.SILVER`.
2. Run `dbt build`. This loads the canonical peer-group seed in BRONZE, then
   materializes the SILVER peer-group mapping, `fct_cotahist_daily_bar`, and
   `dim_asset`.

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

The `B3_MARKET.BRONZE.COTAHIST_LINE` source must exist before building models.
