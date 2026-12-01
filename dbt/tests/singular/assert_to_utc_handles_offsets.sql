-- Time-zone contract: offsets are converted to UTC, naive values are taken as UTC, nulls stay null.
with cases as (
    select '2026-01-01 10:00:00' as raw_value, cast('2026-01-01 10:00:00' as timestamp) as expected
    union all select '2026-01-01T10:00:00+02:00', cast('2026-01-01 08:00:00' as timestamp)
    union all select '2026-01-01T03:00:00-05:00', cast('2026-01-01 08:00:00' as timestamp)
    union all select '2026-01-01 08:00:00Z',      cast('2026-01-01 08:00:00' as timestamp)
    union all select '2025-12-31 23:30:00-01:00', cast('2026-01-01 00:30:00' as timestamp)  -- crosses midnight
)
select * from cases
where {{ to_utc('raw_value') }} is distinct from expected
