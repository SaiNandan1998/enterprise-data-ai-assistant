select
    subscription_id,
    account_id,
    plan_id,
    cast(start_date as date)                 as start_date,
    cast(nullif(cast(end_date as varchar), '') as date) as end_date,
    cast(seats as integer)                   as seats,
    status,
    cast(mrr as decimal(12, 2))              as mrr
from {{ source('raw', 'subscriptions') }}
