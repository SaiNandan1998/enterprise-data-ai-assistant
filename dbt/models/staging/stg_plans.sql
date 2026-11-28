select
    plan_id,
    plan_name,
    cast(price_per_seat_month as decimal(10, 2)) as price_per_seat_month,
    sla_tier
from {{ source('raw', 'plans') }}
