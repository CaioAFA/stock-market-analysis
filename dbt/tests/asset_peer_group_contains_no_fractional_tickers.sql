select ticker
from {{ ref('asset_peer_group') }}
where right(ticker, 1) = 'F'
