select
    account_id,
    week_start,
    max(active_users)            as active_users,
    sum(events)                  as events,
    count(distinct feature)      as features_used
from {{ ref('stg_product_usage') }}
group by 1, 2
