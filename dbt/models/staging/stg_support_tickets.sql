select
    ticket_id,
    account_id,
    cast(created_at as timestamp)                              as created_at,
    priority,
    category,
    status,
    cast(first_response_minutes as integer)                    as first_response_minutes,
    cast(nullif(cast(resolved_at as varchar), '') as timestamp) as resolved_at,
    cast(nullif(cast(csat_score as varchar), '') as integer)    as csat_score
from {{ source('raw', 'support_tickets') }}
