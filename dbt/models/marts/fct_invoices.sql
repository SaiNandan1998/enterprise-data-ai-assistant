select
    i.invoice_id,
    i.account_id,
    a.account_name,
    a.segment,
    i.invoice_date,
    i.amount,
    i.status,
    i.paid_date,
    date_diff('day', i.invoice_date, i.paid_date)                      as days_to_pay,
    i.status in ('open', 'overdue')                                    as is_unpaid,
    case when i.status = 'overdue'
         then date_diff('day', i.invoice_date, date '{{ var("as_of_date") }}') end as days_overdue
from {{ ref('stg_invoices') }} i
join {{ ref('stg_accounts') }} a using (account_id)
