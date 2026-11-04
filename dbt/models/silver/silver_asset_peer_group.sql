with bronze_asset_peer_group as (
    select
        ticker,
        peer_group
    from {{ ref('asset_peer_group') }}
)

select
    ticker,
    peer_group
from bronze_asset_peer_group

union all

select
    concat(ticker, 'F') as ticker,
    peer_group
from bronze_asset_peer_group
;
