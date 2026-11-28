-- One row per account per calendar month in which the account had an active subscription.
-- MRR is attributed to the subscription active on the first day of the month (or that started in it).
with months as (
    select
        s.*,
        cast(unnest(generate_series(date_trunc('month', s.start_date),
                                    date_trunc('month', s.effective_end_date),
                                    interval 1 month)) as date) as month_start
    from {{ ref('int_subscriptions_enriched') }} s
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
join {{ ref('stg_accounts') }} a using (account_id)
where d.rn = 1
