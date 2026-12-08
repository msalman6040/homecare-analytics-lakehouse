select
    authorization_id,
    client_id,
    payer,
    {{ to_num('weekly_hours_authorized') }} as weekly_hours_authorized,
    {{ to_date('start_date') }}             as start_date,
    {{ to_date('end_date') }}               as end_date,
    {{ to_date('_service_date') }}          as extract_date
from {{ source('raw', 'authorizations') }}
