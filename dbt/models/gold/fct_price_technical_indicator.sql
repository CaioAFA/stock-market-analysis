{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key=['ticker', 'trade_date']
    )
}}

with recursive source_price_bars as (
    select
        ticker,
        trade_date,
        high_price,
        low_price,
        open_price,
        close_price
    from {{ ref('fct_cotahist_daily_bar') }}
    -- Get only the most recent record for each ticker and trade_date in case of duplicates
    qualify row_number() over (
        partition by ticker, trade_date
        order by loaded_at_utc desc, source_line_key desc
    ) = 1
),

scoped_price_bars as (
    select *
    from source_price_bars
    {% if is_incremental() %}
    qualify row_number() over (
        partition by ticker
        order by trade_date desc
    ) <= 399
    {% endif %}
),

ordered_price_bars as (
    select
        scoped_price_bars.*,
        row_number() over (
            partition by ticker
            order by trade_date
        ) as bar_number,
        row_number() over (
            partition by ticker
            order by trade_date desc
        ) as descending_bar_number,
        avg(close_price::number(38, 10)) over (
            partition by ticker
            order by trade_date
            rows between 8 preceding and current row
        ) as ema_9_seed,
        avg(close_price::number(38, 10)) over (
            partition by ticker
            order by trade_date
            rows between 20 preceding and current row
        ) as ema_21_seed
    from scoped_price_bars
),

{{ exponential_moving_average('ema_9', 'ordered_price_bars', 9, 'ema_9_seed', 'ema_9_close') }},

{{ exponential_moving_average('ema_21', 'ordered_price_bars', 21, 'ema_21_seed', 'ema_21_close') }},

calculated_indicators as (
    select
        ordered_price_bars.ticker,
        ordered_price_bars.trade_date,
        ordered_price_bars.high_price,
        ordered_price_bars.low_price,
        ordered_price_bars.open_price,
        ordered_price_bars.close_price,
        ema_9.ema_9_close,
        ema_21.ema_21_close,
        {{ weighted_moving_average('ordered_price_bars.close_price', 'ordered_price_bars.bar_number', 'ordered_price_bars.ticker', 'ordered_price_bars.trade_date', 50) }}
            as wma_50_close,
        {{ weighted_moving_average('ordered_price_bars.close_price', 'ordered_price_bars.bar_number', 'ordered_price_bars.ticker', 'ordered_price_bars.trade_date', 200) }}
            as wma_200_close,
        ordered_price_bars.descending_bar_number
    from ordered_price_bars
    left join ema_9
        on ordered_price_bars.ticker = ema_9.ticker
        and ordered_price_bars.trade_date = ema_9.trade_date
    left join ema_21
        on ordered_price_bars.ticker = ema_21.ticker
        and ordered_price_bars.trade_date = ema_21.trade_date
)

select
    ticker,
    trade_date,
    high_price,
    low_price,
    open_price,
    close_price,
    ema_9_close,
    ema_21_close,
    wma_50_close,
    wma_200_close
from calculated_indicators
{% if is_incremental() %}
-- Preserve the full history loaded by a full refresh while replacing recent values.
where descending_bar_number <= 200
{% endif %}
