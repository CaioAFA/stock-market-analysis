{{ config(materialized='table') }}

with fact_tickers as (
    select distinct ticker
    from {{ ref('fct_cotahist_daily_bar') }}
),

asset_peer_groups as (
    select
        ticker,
        peer_group
    from {{ ref('silver_asset_peer_group') }}
),

asset_source as (
    select
        concat_ws(
            '|',
            s3_bucket,
            s3_key,
            coalesce(s3_version_id, '__unversioned__'),
            line_number::varchar
        ) as source_line_key,
        trim(ticker_raw) as ticker,
        trim(issuer_name_raw) as issuer_name,
        trim(security_specification_raw) as security_specification,
        trim(isin_raw) as isin,
        try_to_decimal(trim(term_raw)) as term,
        trim(reference_currency_raw) as reference_currency,
        loaded_at_utc,
        try_to_decimal(trim(bdi_code_raw)) as bdi_code
    from {{ source('bronze', 'cotahist_line') }}
    where record_type = '01'
        and market_type_raw in (10, 20)
),

ranked_assets as (
    select
        asset_source.*,
        row_number() over (
            partition by asset_source.ticker
            order by asset_source.loaded_at_utc desc, asset_source.source_line_key desc
        ) as latest_record_rank
    from asset_source
    inner join fact_tickers
        on asset_source.ticker = fact_tickers.ticker
)

select
    ranked_assets.ticker,
    ranked_assets.issuer_name,
    ranked_assets.security_specification,
    ranked_assets.isin,
    ranked_assets.term,
    ranked_assets.reference_currency,
    ranked_assets.bdi_code,
    asset_peer_groups.peer_group
from ranked_assets
left join asset_peer_groups
    on ranked_assets.ticker = asset_peer_groups.ticker
where ranked_assets.latest_record_rank = 1
;
