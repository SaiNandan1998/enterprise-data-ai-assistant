-- One row per account per calendar month in which the account had an active subscription.
-- If a plan changed mid-month, the subscription that started most recently wins that month.
with spans as (
    select
        s.*,
        cast(date_trunc('month', s.start_date) as date)          as first_month,
        cast(date_trunc('month', s.effective_end_date) as date)  as last_month
    from {{ ref('int_subscriptions_enriched') }} s
),
months as (
    select sp.*, m.month_start
    from spans sp
    join {{ ref('int_month_spine') }} m
      on m.month_start between sp.first_month and sp.last_month
),
dedup as (
    select *, row_number() over (partition by account_id, month_start order by start_date desc) as rn
    from months
)
select
    d.account_id,
    a.segment,
    a.region,
    d.month_start,
    d.plan_name,
    d.seats,
    d.mrr
from dedup d
join {{ ref('stg_accounts') }} a on a.account_id = d.account_id
where d.rn = 1
