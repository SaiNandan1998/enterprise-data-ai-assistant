{#- SCD2 / validity-range integrity: two versions of the same entity must not be in force at the same
    time. Ranges are [start, end) and a null end means "still open". Returns every overlapping pair. -#}
{% test no_overlapping_ranges(model, partition_by, start_column, end_column, id_column) %}
with r as (
    select {{ partition_by }} as k, {{ id_column }} as id, {{ start_column }} as s,
           coalesce({{ end_column }}, cast('9999-12-31' as date)) as e
    from {{ model }}
)
select a.k, a.id as id_a, b.id as id_b, a.s as start_a, a.e as end_a, b.s as start_b, b.e as end_b
from r a
join r b on a.k = b.k and a.id < b.id and a.s < b.e and b.s < a.e
{% endtest %}
