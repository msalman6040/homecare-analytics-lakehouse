select
    c.client_id,
    c.borough,
    c.preferred_language,
    c.payer,
    c.home_lat,
    c.home_lon,
    c.admission_date,
    a.weekly_hours_authorized
from {{ ref('slv_clients') }} c
left join {{ ref('slv_authorizations') }} a
    on a.client_id = c.client_id
