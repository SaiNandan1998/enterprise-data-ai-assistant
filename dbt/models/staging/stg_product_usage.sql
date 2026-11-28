select
    account_id,
    cast(week_start as date)       as week_start,
    feature,
    cast(active_users as integer)  as active_users,
    cast(events as bigint)         as events
from {{ source('raw', 'product_usage') }}
