select
    ticker,
    trade_date
from {{ ref('fct_price_technical_indicator') }}
group by ticker, trade_date
having count(*) > 1
