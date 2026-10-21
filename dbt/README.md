# B3 Market dbt project

_powered by dbt v2_

This project transforms B3 COTAHIST bronze records into queryable market-data
models. The bronze source remains lossless; silver models apply documented
fixed-width parsing semantics without deduplicating overlapping source files.

To get started:
1. Set up the `b3_market` profile in `~/.dbt/profiles.yml`. Its target should
   build to `B3_MARKET.SILVER`, with a role that can select from
   `B3_MARKET.BRONZE` and create tables in `B3_MARKET.SILVER`.
2. Run `dbt build`. The first model materializes `silver_cotahist_daily_bar`.

`silver_cotahist_daily_bar` is incremental. Normal builds read bronze lines
loaded since 24 hours before the target's newest `loaded_at_utc` value, then
merge them by `source_line_key`, so retries do not create duplicates. Run the
following after a parsing-logic change that must be applied to historical rows:

```bash
dbt build --select silver_cotahist_daily_bar --full-refresh
```

The `B3_MARKET.BRONZE.COTAHIST_LINE` source must exist before building models.
