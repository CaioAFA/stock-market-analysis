{% macro weighted_moving_average(value_column, sequence_column, partition_column, order_column, period) %}
    case
        when count({{ value_column }}) over (
            partition by {{ partition_column }}
            order by {{ order_column }}
            rows between {{ period - 1 }} preceding and current row
        ) = {{ period }}
        then (
            sum({{ sequence_column }} * {{ value_column }}) over (
                partition by {{ partition_column }}
                order by {{ order_column }}
                rows between {{ period - 1 }} preceding and current row
            )
            - ({{ sequence_column }} - {{ period }}) * sum({{ value_column }}) over (
                partition by {{ partition_column }}
                order by {{ order_column }}
                rows between {{ period - 1 }} preceding and current row
            )
        ) / {{ period * (period + 1) / 2 }}
    end
{% endmacro %}


{% macro exponential_moving_average(cte_name, source_cte, period, seed_column, output_column) %}
{{ cte_name }} (ticker, trade_date, bar_number, {{ output_column }}) as (
    select
        ticker,
        trade_date,
        bar_number,
        {{ seed_column }} as {{ output_column }}
    from {{ source_cte }}
    where bar_number = {{ period }}

    union all

    select
        source_bars.ticker,
        source_bars.trade_date,
        source_bars.bar_number,
        cast(
            source_bars.close_price * (2.0::float / {{ period + 1 }})
            + previous_ema.{{ output_column }} * (1.0 - (2.0::float / {{ period + 1 }}))
            as number(38, 10)
        ) as {{ output_column }}
    from {{ source_cte }} as source_bars
    inner join {{ cte_name }} as previous_ema
        on source_bars.ticker = previous_ema.ticker
        and source_bars.bar_number = previous_ema.bar_number + 1
)
{% endmacro %}
