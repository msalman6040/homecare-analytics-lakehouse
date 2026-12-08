select
    caregiver_id,
    first_name,
    last_name,
    home_borough,
    primary_language,
    {{ to_num('hourly_rate') }}      as hourly_rate,
    {{ to_date('hire_date') }}       as hire_date,
    lower(status)                    as status,
    {{ to_ts('updated_at') }}        as updated_at,
    {{ to_date('_service_date') }}   as extract_date,
    {{ to_ts('_loaded_at') }}        as _loaded_at
from {{ source('raw', 'caregivers') }}
