with source_price_bars as (
    select distinct
        ticker,
        trade_date
    from {{ ref('fct_cotahist_daily_bar') }}
),

indicator_price_bars as (
    select
        ticker,
        trade_date
    from {{ ref('fct_price_technical_indicator') }}
)

select
    source_price_bars.ticker,
    source_price_bars.trade_date
from source_price_bars
left join indicator_price_bars
    on source_price_bars.ticker = indicator_price_bars.ticker
    and source_price_bars.trade_date = indicator_price_bars.trade_date
where indicator_price_bars.ticker is null
