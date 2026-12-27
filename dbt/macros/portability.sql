{# SQL that differs between Trino (the local lab) and Databricks (phase 7). Each macro
   dispatches on the adapter: trino__ for the local lab, databricks__ for the port. #}

{# A timestamp without time zone, as the source strings are local Brazilian times.
   Trino: timestamp(6). Databricks: timestamp_ntz (its plain timestamp carries a time zone). #}
{% macro timestamp_type() -%}
    {{ return(adapter.dispatch('timestamp_type')()) }}
{%- endmacro %}

{% macro trino__timestamp_type() -%}timestamp(6){%- endmacro %}
{% macro databricks__timestamp_type() -%}timestamp_ntz{%- endmacro %}

{# One row per day from start_date to end_date (inclusive), as a column named date_day. #}
{% macro days_between(start_date, end_date) -%}
    {{ return(adapter.dispatch('days_between')(start_date, end_date)) }}
{%- endmacro %}

{% macro trino__days_between(start_date, end_date) -%}
select cast(d as date) as date_day
from unnest(sequence(date '{{ start_date }}', date '{{ end_date }}', interval '1' day)) as t(d)
{%- endmacro %}

{% macro databricks__days_between(start_date, end_date) -%}
select explode(sequence(date '{{ start_date }}', date '{{ end_date }}', interval 1 day)) as date_day
{%- endmacro %}

{# A post-hook: write each documented column's description as a column comment. Databricks only:
   dbt-databricks 1.13.2 skips column comments on managed Iceberg tables, though Unity Catalog takes
   COMMENT ON COLUMN. The statements run here and the hook returns no SQL of its own. #}
{% macro column_comments() -%}
    {{ return(adapter.dispatch('column_comments')()) }}
{%- endmacro %}

{% macro default__column_comments() -%}{%- endmacro %}

{% macro databricks__column_comments() -%}
    {%- if execute -%}
        {%- for name, column in model.columns.items() if column.description -%}
            {%- set text = column.description | trim | replace('\\', '\\\\') | replace("'", "\\'") -%}
            {%- do run_query("comment on column " ~ this ~ "." ~ adapter.quote(name) ~ " is '" ~ text ~ "'") -%}
        {%- endfor -%}
    {%- endif -%}
{%- endmacro %}
