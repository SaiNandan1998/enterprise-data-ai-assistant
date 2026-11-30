select
    i.invoice_id,
    i.account_id,
    a.account_name,
    a.segment,
    i.invoice_date,
    i.amount,
    i.status,
    i.paid_date,
    {{ dbt.datediff('i.invoice_date', 'i.paid_date', 'day') }}        as days_to_pay,
    i.status in ('open', 'overdue')                                    as is_unpaid,
    case when i.status = 'overdue'
         then {{ dbt.datediff('i.invoice_date', "cast('" ~ var('as_of_date') ~ "' as date)", 'day') }} end as days_overdue
from {{ ref('stg_invoices') }} i
join {{ ref('stg_accounts') }} a using (account_id)
