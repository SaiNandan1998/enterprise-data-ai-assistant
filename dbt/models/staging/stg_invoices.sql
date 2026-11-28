select
    invoice_id,
    account_id,
    cast(invoice_date as date)                         as invoice_date,
    cast(amount as decimal(12, 2))                     as amount,
    status,
    cast(nullif(cast(paid_date as varchar), '') as date) as paid_date
from {{ source('raw', 'invoices') }}
