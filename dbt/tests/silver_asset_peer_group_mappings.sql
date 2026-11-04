with bronze_mappings as (
    select
        ticker,
        peer_group
    from {{ ref('asset_peer_group') }}
),

expected_mappings as (
    select
        ticker,
        peer_group
    from bronze_mappings

    union all

    select
        concat(ticker, 'F') as ticker,
        peer_group
    from bronze_mappings
),

actual_mappings as (
    select
        ticker,
        peer_group
    from {{ ref('silver_asset_peer_group') }}
),

mapping_differences as (
    select * from expected_mappings
    minus
    select * from actual_mappings

    union all

    select * from actual_mappings
    minus
    select * from expected_mappings
)

select *
from mapping_differences
