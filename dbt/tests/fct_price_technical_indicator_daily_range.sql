with invalid_daily_ranges as (
    select
        ticker,
        trade_date,
        high_price,
        low_price,
        close_price
    from {{ ref('fct_price_technical_indicator') }}
    where high_price is null
        or low_price is null
        or high_price < low_price
        or close_price < low_price
        or close_price > high_price
)

select *
from invalid_daily_ranges
