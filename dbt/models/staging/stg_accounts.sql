select
    account_id,
    trim(account_name)            as account_name,
    industry,
    region,
    segment,
    cast(created_date as date)    as created_date,
    csm_owner,
    lower(admin_email)            as admin_email,   -- PII
    admin_phone                                     -- PII
from {{ source('raw', 'accounts') }}
