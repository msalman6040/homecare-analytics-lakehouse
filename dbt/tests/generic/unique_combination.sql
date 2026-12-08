{% test unique_combination(model, combination_of_columns) %}
-- Fails when the combination of columns is not unique (checks model grain).
select {{ combination_of_columns | join(', ') }}, count(*) as n
from {{ model }}
group by {{ combination_of_columns | join(', ') }}
having count(*) > 1
{% endtest %}
