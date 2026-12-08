select
    client_id,
    borough,
    preferred_language,
    payer,
    {{ to_num('home_lat') }}         as home_lat,
    {{ to_num('home_lon') }}         as home_lon,
    {{ to_date('admission_date') }}  as admission_date,
    {{ to_date('_service_date') }}   as extract_date
from {{ source('raw', 'clients') }}
