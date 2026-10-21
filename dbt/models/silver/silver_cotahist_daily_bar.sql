{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='source_line_key'
    )
}}

with detail_lines as (
    select
        s3_bucket,
        s3_key,
        s3_version_id,
        line_number,
        trade_date_raw,
        bdi_code_raw,
        ticker_raw,
        market_type_raw,
        issuer_name_raw,
        security_specification_raw,
        term_raw,
        reference_currency_raw,
        open_price_raw,
        high_price_raw,
        low_price_raw,
        average_price_raw,
        close_price_raw,
        best_bid_price_raw,
        best_ask_price_raw,
        trade_count_raw,
        traded_quantity_raw,
        traded_volume_raw,
        exercise_price_raw,
        option_indicator_raw,
        maturity_date_raw,
        quotation_factor_raw,
        exercise_price_points_raw,
        isin_raw,
        distribution_number_raw,
        loaded_at_utc
    from {{ source('bronze', 'cotahist_line') }}
    where record_type = '01'
        AND market_type_raw in (10, 20) -- Only stock market actions
    {% if is_incremental() %}
      and loaded_at_utc >= (
          select dateadd(
              hour,
              -24,
              coalesce(max(loaded_at_utc), to_timestamp_tz('1970-01-01 00:00:00 +00:00'))
          )
          from {{ this }}
      )
    {% endif %}
),

parsed as (
    select
        concat_ws(
            '|',
            s3_bucket,
            s3_key,
            coalesce(s3_version_id, '__unversioned__'),
            line_number::varchar
        ) as source_line_key,
        s3_bucket,
        s3_key,
        s3_version_id,
        line_number,
        try_to_date(nullif(trim(trade_date_raw), ''), 'YYYYMMDD') as trade_date,
        try_to_decimal(trim(bdi_code_raw)) as bdi_code,
        trim(ticker_raw) as ticker,
        try_to_decimal(trim(market_type_raw)) as market_type,
        trim(issuer_name_raw) as issuer_name,
        trim(security_specification_raw) as security_specification,
        try_to_decimal(trim(term_raw)) as term,
        trim(reference_currency_raw) as reference_currency,
        try_to_decimal(nullif(trim(open_price_raw), ''), 38, 0) / 100 as open_price,
        try_to_decimal(nullif(trim(high_price_raw), ''), 38, 0) / 100 as high_price,
        try_to_decimal(nullif(trim(low_price_raw), ''), 38, 0) / 100 as low_price,
        try_to_decimal(nullif(trim(average_price_raw), ''), 38, 0) / 100 as average_price,
        try_to_decimal(nullif(trim(close_price_raw), ''), 38, 0) / 100 as close_price,
        try_to_decimal(nullif(trim(best_bid_price_raw), ''), 38, 0) / 100 as best_bid_price,
        try_to_decimal(nullif(trim(best_ask_price_raw), ''), 38, 0) / 100 as best_ask_price,
        try_to_number(nullif(trim(trade_count_raw), '')) as trade_count,
        try_to_number(nullif(trim(traded_quantity_raw), '')) as traded_quantity,
        try_to_decimal(nullif(trim(traded_volume_raw), ''), 38, 0) / 100 as traded_volume,
        try_to_decimal(nullif(trim(exercise_price_raw), ''), 38, 0) / 100 as exercise_price,
        trim(option_indicator_raw) as option_indicator,
        case trim(maturity_date_raw)
            when '99991231' then null
            else try_to_date(nullif(trim(maturity_date_raw), ''), 'YYYYMMDD')
        end as maturity_date,
        try_to_number(nullif(trim(quotation_factor_raw), '')) as quotation_factor,
        try_to_decimal(nullif(trim(exercise_price_points_raw), ''), 38, 0) / 1000000
            as exercise_price_points,
        trim(isin_raw) as isin,
        try_to_decimal(trim(distribution_number_raw)) as distribution_number,
        loaded_at_utc
    from detail_lines
)

select
    source_line_key,
    s3_bucket,
    s3_key,
    s3_version_id,
    line_number,
    trade_date,
    bdi_code,
    ticker,
    market_type,
    issuer_name,
    security_specification,
    term,
    reference_currency,
    open_price,
    high_price,
    low_price,
    average_price,
    close_price,
    best_bid_price,
    best_ask_price,
    trade_count,
    traded_quantity,
    traded_volume,
    exercise_price,
    option_indicator,
    maturity_date,
    quotation_factor,
    exercise_price_points,
    isin,
    distribution_number,
    loaded_at_utc
from parsed
;
