{# Fails for every row where the expression is false. #}
{% test expression_is_true(model, expression, column_name=none) %}
select * from {{ model }} where not ({{ expression }})
{% endtest %}

{# Fails for every combination of the columns that occurs more than once (portable: no casts). #}
{% test unique_combination(model, columns) %}
select {{ columns | join(', ') }}, count(*) as occurrences
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1
{% endtest %}

{# Fails when the model's row count differs from another relation's. #}
{% test row_count_equals(model, compare_to) %}
select a.n as model_rows, b.n as compare_rows
from (select count(*) as n from {{ model }}) a
cross join (select count(*) as n from {{ compare_to }}) b
where a.n <> b.n
{% endtest %}
