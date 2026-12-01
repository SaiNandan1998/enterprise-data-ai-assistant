select
    ticket_id,
    account_id,
    {{ to_utc('created_at') }}                                 as created_at,  -- UTC
    priority,
    category,
    status,
    cast(first_response_minutes as integer)                    as first_response_minutes,
    {{ to_utc("nullif(cast(resolved_at as varchar), '')") }} as resolved_at,  -- UTC
    cast(nullif(cast(csat_score as varchar), '') as integer)    as csat_score
from {{ source('raw', 'support_tickets') }}
