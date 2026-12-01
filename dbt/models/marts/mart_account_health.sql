-- Customer health snapshot as of var('as_of_date'). One row per currently active account.
{% set as_of = "cast('" ~ var('as_of_date') ~ "' as date)" %}
with usage as (
    select
        account_id,
        avg(case when week_start >  {{ as_of }} - interval '28 days' then active_users end) as avg_users_last_4w,
        avg(case when week_start <= {{ as_of }} - interval '28 days'
                  and week_start >  {{ as_of }} - interval '56 days' then active_users end) as avg_users_prior_4w
    from {{ ref('fct_product_usage_weekly') }}
    group by 1
),
tickets as (
    select
        account_id,
        count(*)                                              as tickets_90d,
        count(*) filter (where is_sla_breached)               as sla_breaches_90d,
        avg(csat_score)                                       as avg_csat_90d
    from {{ ref('fct_support_tickets') }}
    where created_at > {{ as_of }} - interval '90 days'
    group by 1
),
billing as (
    select account_id, count(*) filter (where status = 'overdue') as overdue_invoices,
           sum(amount) filter (where status = 'overdue')        as overdue_amount
    from {{ ref('fct_invoices') }}
    group by 1
),
scored as (
    select
        a.account_id, a.account_name, a.segment, a.region, a.csm_owner, a.current_plan, a.current_mrr,
        round(u.avg_users_last_4w, 1)  as avg_users_last_4w,
        round(u.avg_users_prior_4w, 1) as avg_users_prior_4w,
        -- null-safe: no usage rows in the last 4 weeks after having some before is a 100% drop,
        -- not "unknown"; a 0 baseline can't produce a percentage (division by zero -> null + status)
        round(100.0 * (coalesce(u.avg_users_last_4w, 0) - u.avg_users_prior_4w)
              / nullif(u.avg_users_prior_4w, 0), 1)
                                       as usage_change_pct,
        case
            when u.account_id is null
              or (u.avg_users_last_4w is null and u.avg_users_prior_4w is null) then 'no_usage_data'
            when coalesce(u.avg_users_prior_4w, 0) = 0 then 'no_baseline'
            else 'ok'
        end                            as usage_data_status,
        coalesce(t.tickets_90d, 0)      as tickets_90d,
        coalesce(t.sla_breaches_90d, 0) as sla_breaches_90d,
        round(t.avg_csat_90d, 2)        as avg_csat_90d,
        coalesce(b.overdue_invoices, 0) as overdue_invoices,
        coalesce(b.overdue_amount, 0)   as overdue_amount
    from {{ ref('dim_accounts') }} a
    left join usage u   using (account_id)
    left join tickets t using (account_id)
    left join billing b using (account_id)
    where a.is_active
)
select
    *,
    greatest(0, least(100,
        100
        - case when usage_change_pct < -20 then 35 when usage_change_pct < -5 then 15
               when usage_data_status = 'no_usage_data' then 15 else 0 end
        - least(sla_breaches_90d, 5) * 5
        - case when avg_csat_90d < 3 then 15 else 0 end
        - overdue_invoices * 10
    )) as health_score,
    case
        when usage_change_pct < -20 or overdue_invoices > 0 or sla_breaches_90d >= 3 then 'at_risk'
        -- missing usage must never read as healthy: a null comparison is false, which would fall through
        when usage_change_pct < -5 or sla_breaches_90d >= 1 or usage_data_status = 'no_usage_data' then 'watch'
        else 'healthy'
    end as risk_status
from scored
