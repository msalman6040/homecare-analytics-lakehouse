-- Latest known attributes per client (clients arrive in every daily extract).
with ranked as (
    select
        *,
        row_number() over (partition by client_id order by extract_date desc) as _rn
    from {{ ref('brz_clients') }}
)

select client_id, borough, preferred_language, payer, home_lat, home_lon, admission_date
from ranked
where _rn = 1
