{{ config(tags=['technical_indicators']) }}

with recursive input_price_bars as (
    select
        ticker,
        dateadd(day, bar_number - 1, to_date('2026-01-01')) as trade_date,
        base_price + bar_number as close_price
    from (
        select 'AAA3' as ticker, 0 as base_price
        union all
        select 'BBB4' as ticker, 1000 as base_price
    ) as tickers
    cross join (
        select seq4() + 1 as bar_number
        from table(generator(rowcount => 250))
    ) as bars
),

ordered_price_bars as (
    select
        input_price_bars.*,
        row_number() over (
            partition by ticker
            order by trade_date
        ) as bar_number,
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
    from input_price_bars
),

{{ exponential_moving_average('linear_ema_9', 'ordered_price_bars', 9, 'ema_9_seed', 'ema_9_close') }},

{{ exponential_moving_average('linear_ema_21', 'ordered_price_bars', 21, 'ema_21_seed', 'ema_21_close') }},

actual as (
    select
        ordered_price_bars.ticker,
        ordered_price_bars.trade_date,
        linear_ema_9.ema_9_close,
        linear_ema_21.ema_21_close,
        {{ weighted_moving_average('ordered_price_bars.close_price', 'ordered_price_bars.bar_number', 'ordered_price_bars.ticker', 'ordered_price_bars.trade_date', 50) }} as wma_50_close,
        {{ weighted_moving_average('ordered_price_bars.close_price', 'ordered_price_bars.bar_number', 'ordered_price_bars.ticker', 'ordered_price_bars.trade_date', 200) }} as wma_200_close
    from ordered_price_bars
    left join linear_ema_9
        on ordered_price_bars.ticker = linear_ema_9.ticker
        and ordered_price_bars.trade_date = linear_ema_9.trade_date
    left join linear_ema_21
        on ordered_price_bars.ticker = linear_ema_21.ticker
        and ordered_price_bars.trade_date = linear_ema_21.trade_date
),

expected as (
    select
        ticker,
        trade_date,
        case when bar_number >= 9 then base_price + bar_number - 4 end as ema_9_close,
        case when bar_number >= 21 then base_price + bar_number - 10 end as ema_21_close,
        case when bar_number >= 50 then base_price + bar_number - (49.0 / 3) end as wma_50_close,
        case when bar_number >= 200 then base_price + bar_number - (199.0 / 3) end as wma_200_close
    from (
        select
            ticker,
            dateadd(day, bar_number - 1, to_date('2026-01-01')) as trade_date,
            base_price,
            bar_number
        from (
            select 'AAA3' as ticker, 0 as base_price
            union all
            select 'BBB4' as ticker, 1000 as base_price
        ) as tickers
        cross join (
            select seq4() + 1 as bar_number
            from table(generator(rowcount => 250))
        ) as bars
    )
)

select actual.*
from actual
inner join expected
    on actual.ticker = expected.ticker
    and actual.trade_date = expected.trade_date
where iff(actual.ema_9_close is null, 1, 0) <> iff(expected.ema_9_close is null, 1, 0)
    or iff(actual.ema_21_close is null, 1, 0) <> iff(expected.ema_21_close is null, 1, 0)
    or iff(actual.wma_50_close is null, 1, 0) <> iff(expected.wma_50_close is null, 1, 0)
    or iff(actual.wma_200_close is null, 1, 0) <> iff(expected.wma_200_close is null, 1, 0)
    or abs(coalesce(actual.ema_9_close, 0) - coalesce(expected.ema_9_close, 0)) > 0.000001
    or abs(coalesce(actual.ema_21_close, 0) - coalesce(expected.ema_21_close, 0)) > 0.000001
    or abs(coalesce(actual.wma_50_close, 0) - coalesce(expected.wma_50_close, 0)) > 0.000001
    or abs(coalesce(actual.wma_200_close, 0) - coalesce(expected.wma_200_close, 0)) > 0.000001
