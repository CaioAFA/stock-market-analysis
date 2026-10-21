# Raw S3 and Snowflake bronze contract

This is the first data contract for B3 COTAHIST. Its scope ends at bronze.
The 20-stock universe, `BOVA11`, and cash-market code `010` are future query
criteria; they do not restrict raw storage or bronze loading.

## Raw archive in S3

Store the original downloaded ZIP bytes under the existing key convention:

```text
raw/b3/cotahist/granularity=daily/trade_date=YYYY-MM-DD/COTAHIST_DDDMMYYYY.ZIP
raw/b3/cotahist/granularity=annual/year=YYYY/COTAHIST_AYYYY.ZIP
```

Validate the entire archive before upload. A rerun with the same key reuses the
existing object; a size mismatch at that key is a conflict to investigate, not
an overwrite. S3 versioning provides recovery but does not make a key immutable.
Keep the source URL, retrieval time, sizes, source and member names, validation
outcome, and S3 version ID as a manifest alongside the archive. The manifest
must remain available after the Snowflake trial expires.

## Bronze grain and keys

Load **every line** of the TXT member, including its header, all detail
records, and its trailer. Do not restrict tickers, market types, dates, or
record types. Do not deduplicate or discard records because of data-quality
findings. Keep the original line text as a string without trimming, numeric
conversion, price scaling, or field replacement. Bronze also exposes each
documented fixed-width field as its exact, untrimmed character slice; fields
not present for a header or trailer are null. Preserve source order with a
one-based `line_number`. The ZIP in S3 remains the byte-exact source, including
its original line endings.

Two Snowflake bronze tables are proposed:

| Table | Grain | Key and contents |
| --- | --- | --- |
| `bronze_cotahist_file` | One validated S3 object version | S3 bucket, key, and version ID; source URL, `fetched_at_utc`, `loaded_at_utc`, filenames, byte sizes, header generation date, observed line count, validation status. |
| `bronze_cotahist_line` | One TXT line from one S3 object version | (S3 bucket, key, version ID, `line_number`); exact `raw_line`, record type, lossless fixed-width source fields, and `loaded_at_utc`. |

The source-record identity is (S3 bucket, key, version ID, `line_number`).
Replaying the same S3 object version must not add another file or line.
Different source archives may contain the same market quotation; both remain
in bronze.

The *logical* daily bar key for a later parsed model is (`ticker`, `trade_date`,
`bar_interval`), with `bar_interval = '1d'`. `market_type` is retained so a
future model can select `010`. This logical key is **not** a bronze uniqueness
constraint. An annual archive and a daily archive can overlap. Source file,
record number, and S3 object reference provide the provenance needed to resolve
that overlap later.
later.

## Dates and timestamps

`trade_date` is a source date, not an event timestamp. Daily COTAHIST does not
provide an intraday bar time, so no midnight `bar_timestamp` is invented. A
later parsed model can expose `trade_date` as `DATE`. Keep the header's source
generation date separately as `DATE`; it is not the trade date.

`fetched_at_utc` records when the ZIP was obtained. `loaded_at_utc` records
when it entered Snowflake. Both are UTC timestamps and neither is a B3
publication timestamp. Store the original date characters within `raw_line`
even if a convenience date is extracted into file metadata.

## Validation boundary

Before S3 upload, block archives that fail ZIP integrity or source-format
checks: expected one TXT member and matching name, 245-character records,
header and trailer structure, valid dates and numeric encodings, and matching
declared and observed detail counts. Record the result with the source
metadata. A failed archive is not accepted at the raw key.

Coverage of the selected 21 instruments, duplicate logical bars, unusual OHLC
values, and missing trading days are **quality findings**, not bronze row
filters. Record counts and findings for reconciliation. They can make a run
alert or fail a later publishing gate, but must not silently remove source
lines. In particular, an annual archive legitimately has many records for a
ticker, and a daily file need not contain every selected ticker.

## Checks needed before marking the contract implemented

- Re-uploading an existing raw key is a no-op; a size mismatch at that key
  produces a visible conflict.
- Bronze line count equals the source TXT line count, including header and
  trailer, and every decoded line matches character-for-character in order.
- Replaying the same ZIP produces no new bronze rows, while overlapping
  annual and daily archives both remain traceable.
- A malformed archive is rejected before upload, with its reason recorded.
