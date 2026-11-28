-- Attach the SLA tier that was in force when each ticket was opened and evaluate the
-- first-response target from the sla_targets seed.
with ticket_plan as (
    select
        t.*,
        s.plan_name,
        s.sla_tier,
        row_number() over (partition by t.ticket_id order by s.start_date desc) as rn
    from {{ ref('stg_support_tickets') }} t
    left join {{ ref('int_subscriptions_enriched') }} s
        on s.account_id = t.account_id
       and cast(t.created_at as date) >= s.start_date
)
select
    tp.ticket_id,
    tp.account_id,
    tp.created_at,
    tp.priority,
    tp.category,
    tp.status,
    tp.first_response_minutes,
    tp.resolved_at,
    tp.csat_score,
    coalesce(tp.plan_name, 'Starter')     as plan_name,
    coalesce(tp.sla_tier, 'Standard')     as sla_tier,
    st.first_response_target_minutes,
    st.service_credit_pct,
    tp.first_response_minutes > st.first_response_target_minutes as is_sla_breached
from ticket_plan tp
left join {{ ref('sla_targets') }} st
    on st.sla_tier = coalesce(tp.sla_tier, 'Standard')
   and st.priority = tp.priority
where tp.rn = 1
