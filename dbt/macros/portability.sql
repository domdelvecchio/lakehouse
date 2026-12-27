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
