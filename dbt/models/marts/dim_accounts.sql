{{ config(post_hook="{{ grant_non_pii_select(this, ['admin_email', 'admin_phone']) }}") }}

with latest_sub as (
    select *, row_number() over (partition by account_id order by start_date desc) as rn
    from {{ ref('int_subscriptions_enriched') }}
),
first_sub as (
    select account_id, min(start_date) as customer_since
    from {{ ref('int_subscriptions_enriched') }}
    group by 1
)
select
    a.account_id,
    a.account_name,
    a.industry,
    a.region,
    a.segment,
    a.csm_owner,
    a.created_date,
    f.customer_since,
    l.plan_name                                   as current_plan,
    l.sla_tier,
    l.seats                                       as current_seats,
    case when l.end_date is null then l.mrr else 0 end as current_mrr,
    l.end_date is null                            as is_active,
    l.end_date                                    as churn_date,
    a.admin_email,                                -- PII: blocked by the SQL guardrail
    a.admin_phone                                 -- PII: blocked by the SQL guardrail
from {{ ref('stg_accounts') }} a
left join latest_sub l on l.account_id = a.account_id and l.rn = 1
left join first_sub f on f.account_id = a.account_id
