{% test expression_is_true(model, expression) %}
-- Fails (returns rows) wherever the expression is not true.
select *
from {{ model }}
where not ({{ expression }})
{% endtest %}
