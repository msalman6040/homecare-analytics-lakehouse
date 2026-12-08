-- Bronze: raw visits with types applied. No business logic, no row filtering.
select
    visit_id,
    client_id,
    caregiver_id,
    {{ to_date('service_date') }}            as service_date,
    {{ to_ts('scheduled_start') }}           as scheduled_start,
    {{ to_ts('scheduled_end') }}             as scheduled_end,
    lower(trim(visit_status))                as visit_status,
    {{ to_ts('clock_in') }}                  as clock_in,
    {{ to_ts('clock_out') }}                 as clock_out,
    nullif(lower(trim(clock_method)), '')    as clock_method,
    {{ to_num('clock_in_lat') }}             as clock_in_lat,
    {{ to_num('clock_in_lon') }}             as clock_in_lon,
    {{ to_ts('updated_at') }}                as updated_at,
    _batch_id,
    {{ to_ts('_loaded_at') }}                as _loaded_at
from {{ source('raw', 'visits') }}
