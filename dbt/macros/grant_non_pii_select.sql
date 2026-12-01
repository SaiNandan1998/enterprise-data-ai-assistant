{#- Column-level security for PII on Postgres: the assistant's role can read every column of the
    model except the PII ones, so even a query that slipped past the app guardrail is refused by the
    database itself. Runs as a post-hook because dbt recreates the table on every build. -#}
{% macro grant_non_pii_select(relation, pii_columns, role='ai_readonly') %}
    {% if target.type != 'postgres' %}{{ return('select 1') }}{% endif %}
    {% set cols = adapter.get_columns_in_relation(relation) | map(attribute='name')
                  | reject('in', pii_columns) | list %}
    do $$
    begin
        if exists (select 1 from pg_roles where rolname = '{{ role }}') then
            execute 'revoke select on {{ relation }} from {{ role }}';
            execute 'grant select ({{ cols | join(", ") }}) on {{ relation }} to {{ role }}';
        end if;
    end $$
{% endmacro %}
