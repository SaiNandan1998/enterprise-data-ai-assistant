select
    t.ticket_id,
    t.account_id,
    a.account_name,
    a.segment,
    t.created_at,
    cast(t.created_at as date)                           as created_date,
    t.priority,
    t.category,
    t.status,
    t.plan_name,
    t.sla_tier,
    t.first_response_minutes,
    t.first_response_target_minutes,
    t.is_sla_breached,
    t.service_credit_pct,
    round(cast({{ dbt.datediff('t.created_at', 't.resolved_at', 'minute') }} as numeric) / 60.0, 1) as resolution_hours,
    t.csat_score
from {{ ref('int_ticket_sla') }} t
join {{ ref('stg_accounts') }} a using (account_id)
