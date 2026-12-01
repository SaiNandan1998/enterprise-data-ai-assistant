{#- Normalise a source timestamp to UTC (timestamp without time zone).
    Convention: naive source timestamps are already UTC. If a producer starts sending an offset
    ("+02:00", "-05:00", "Z"), it is converted instead of being silently truncated, which is what a
    plain cast to timestamp does in Postgres. Same result on DuckDB and Postgres (tested by
    tests/singular/assert_to_utc_handles_offsets.sql). -#}
{% macro to_utc(expr) -%}
    {{ return(adapter.dispatch('to_utc')(expr)) }}
{%- endmacro %}

{% macro default__to_utc(expr) -%}
    case
        when cast({{ expr }} as varchar) ~ '[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?\s*(Z|[+-][0-9]{2}(:?[0-9]{2})?)$'
            then cast(cast(cast({{ expr }} as varchar) as timestamptz) at time zone 'UTC' as timestamp)
        else cast(cast({{ expr }} as varchar) as timestamp)
    end
{%- endmacro %}

{% macro duckdb__to_utc(expr) -%}
    case
        when regexp_matches(cast({{ expr }} as varchar), '[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?\s*(Z|[+-][0-9]{2}(:?[0-9]{2})?)$')
            then cast(timezone('UTC', cast(cast({{ expr }} as varchar) as timestamptz)) as timestamp)
        else cast(cast({{ expr }} as varchar) as timestamp)
    end
{%- endmacro %}
