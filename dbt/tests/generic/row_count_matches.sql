{#- Fan-out guard: a fact built by joining dimensions must keep exactly the grain of its driving
    model. A duplicated dimension key (many-to-many join) silently multiplies rows and every sum. -#}
{% test row_count_matches(model, compare_model, compare_filter="1 = 1") %}
with a as (select count(*) as n from {{ model }}),
     b as (select count(*) as n from {{ compare_model }} where {{ compare_filter }})
select a.n as model_rows, b.n as expected_rows from a cross join b where a.n <> b.n
{% endtest %}
