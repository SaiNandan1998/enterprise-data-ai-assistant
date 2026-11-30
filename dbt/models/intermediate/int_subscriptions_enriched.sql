-- One row per subscription period, enriched with plan attributes.
select
    s.subscription_id,
    s.account_id,
    s.plan_id,
    p.plan_name,
    p.sla_tier,
    s.start_date,
    s.end_date,
    coalesce(s.end_date, cast('{{ var("as_of_date") }}' as date)) as effective_end_date,
    s.seats,
    s.status,
    s.mrr
from {{ ref('stg_subscriptions') }} s
join {{ ref('stg_plans') }} p using (plan_id)
