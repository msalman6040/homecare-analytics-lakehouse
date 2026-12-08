-- Every completed visit with worked time must have a labor cost. A null here
-- would mean the point-in-time caregiver join missed a pay-rate version.
select visit_id
from {{ ref('fct_visits') }}
where visit_status = 'completed'
  and worked_minutes is not null
  and caregiver_labor_cost is null
