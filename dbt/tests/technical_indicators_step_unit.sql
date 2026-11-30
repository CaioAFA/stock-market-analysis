{{ config(tags=['technical_indicators']) }}

with recursive input_price_bars as (
    select
        'STEP3' as ticker,
        dateadd(day, bar_number - 1, to_date('2026-01-01')) as trade_date,
        case when bar_number = 21 then 20 else 10 end as close_price
    from (
        select seq4() + 1 as bar_number
        from table(generator(rowcount => 21))
    )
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

{{ exponential_moving_average('step_ema_9', 'ordered_price_bars', 9, 'ema_9_seed', 'ema_9_close') }},

{{ exponential_moving_average('step_ema_21', 'ordered_price_bars', 21, 'ema_21_seed', 'ema_21_close') }},

actual as (
    select
        ordered_price_bars.trade_date,
        step_ema_9.ema_9_close,
        step_ema_21.ema_21_close
    from ordered_price_bars
    left join step_ema_9
        on ordered_price_bars.ticker = step_ema_9.ticker
        and ordered_price_bars.trade_date = step_ema_9.trade_date
    left join step_ema_21
        on ordered_price_bars.ticker = step_ema_21.ticker
        and ordered_price_bars.trade_date = step_ema_21.trade_date
),

expected as (
    select
        dateadd(day, bar_number - 1, to_date('2026-01-01')) as trade_date,
        case
            when bar_number < 9 then null
            when bar_number = 21 then 12
            else 10
        end as ema_9_close,
        case when bar_number >= 21 then 220.0 / 21 end as ema_21_close
    from (
        select seq4() + 1 as bar_number
        from table(generator(rowcount => 21))
    )
)

select actual.*
from actual
inner join expected
    on actual.trade_date = expected.trade_date
where iff(actual.ema_9_close is null, 1, 0) <> iff(expected.ema_9_close is null, 1, 0)
    or iff(actual.ema_21_close is null, 1, 0) <> iff(expected.ema_21_close is null, 1, 0)
    or abs(coalesce(actual.ema_9_close, 0) - coalesce(expected.ema_9_close, 0)) > 0.000001
    or abs(coalesce(actual.ema_21_close, 0) - coalesce(expected.ema_21_close, 0)) > 0.000001
