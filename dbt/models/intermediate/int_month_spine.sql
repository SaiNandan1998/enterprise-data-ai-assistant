-- One row per calendar month from the first possible subscription month to the as-of month.
-- Recursive CTE instead of generate_series so the model runs unchanged on DuckDB and Postgres.
with recursive months as (
    select cast('2024-01-01' as date) as month_start
    union all
    select cast(month_start + interval '1 month' as date)
    from months
    where month_start < cast(date_trunc('month', cast('{{ var("as_of_date") }}' as date)) as date)
)
select month_start from months
