with ranked as (
    select
        *,
        row_number() over (partition by authorization_id order by extract_date desc) as _rn
    from {{ ref('brz_authorizations') }}
)

select authorization_id, client_id, payer, weekly_hours_authorized, start_date, end_date
from ranked
where _rn = 1
