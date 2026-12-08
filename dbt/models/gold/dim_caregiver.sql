-- Current view of each caregiver plus tenure. Full history: slv_caregiver_history.
select
    caregiver_id,
    first_name || ' ' || last_name     as caregiver_name,
    home_borough,
    primary_language,
    hourly_rate                         as current_hourly_rate,
    hire_date,
    status,
    valid_from                          as current_since
from {{ ref('slv_caregiver_history') }}
where is_current
