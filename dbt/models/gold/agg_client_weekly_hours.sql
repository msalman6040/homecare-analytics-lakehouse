-- Grain: one row per client per week (weeks start Monday).
-- Compares delivered, billable hours with the payer's weekly authorization so
-- the office can catch under-service (risk to the client) and over-service
-- (hours the payer will not reimburse).

with visits as (
    select
        client_id,
        {{ week_start('service_date') }} as week_start,
        worked_minutes,
        billable_minutes,
        visit_status
    from {{ ref('fct_visits') }}
)

select
    v.client_id,
    v.week_start,
    c.payer,
    c.weekly_hours_authorized,
    round(sum(coalesce(v.worked_minutes, 0)) / 60.0, 2)           as hours_worked,
    round(sum(v.billable_minutes) / 60.0, 2)                       as hours_billable,
    sum(case when v.visit_status = 'missed' then 1 else 0 end)     as missed_visits,
    round(sum(v.billable_minutes) / 60.0
          / nullif(c.weekly_hours_authorized, 0), 3)               as authorization_utilization,
    case when sum(v.billable_minutes) / 60.0 > c.weekly_hours_authorized
         then 1 else 0 end                                         as is_over_authorized
from visits v
left join {{ ref('dim_client') }} c
    on c.client_id = v.client_id
group by v.client_id, v.week_start, c.payer, c.weekly_hours_authorized
