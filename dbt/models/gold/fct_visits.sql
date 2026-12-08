-- Grain: one row per scheduled visit.
--
-- EVV compliance follows the spirit of the 21st Century Cures Act rule: a visit
-- is compliant when it was electronically verified (app GPS or phone IVR),
-- has both a clock-in and a clock-out, and (for GPS) was clocked in near the
-- client's home. Manual entries need office review before billing.

with v as (
    select * from {{ ref('slv_visits') }}
),

clients as (
    select * from {{ ref('dim_client') }}
),

-- caregiver attributes as of the visit date (point-in-time join on SCD2)
cg as (
    select * from {{ ref('slv_caregiver_history') }}
),

joined as (

    select
        v.*,
        c.payer,
        c.borough                       as client_borough,
        c.preferred_language            as client_language,
        cg.hourly_rate                  as caregiver_rate_at_visit,
        cg.primary_language             as caregiver_language,
        case when v.clock_method = 'app_gps' and v.clock_in_lat is not null
             then {{ haversine_m('c.home_lat', 'c.home_lon', 'v.clock_in_lat', 'v.clock_in_lon') }}
        end                             as clock_in_distance_m
    from v
    left join clients c
        on c.client_id = v.client_id
    left join cg
        on  cg.caregiver_id = v.caregiver_id
        and v.service_date >= cg.valid_from
        and (cg.valid_to is null or v.service_date < cg.valid_to)

)

select
    visit_id,
    service_date,
    client_id,
    caregiver_id,
    payer,
    client_borough,
    visit_status,
    clock_method,
    scheduled_start,
    scheduled_end,
    clock_in,
    clock_out,
    scheduled_minutes,
    worked_minutes,
    minutes_late,
    round(clock_in_distance_m, 1)                                            as clock_in_distance_m,
    case when client_language = caregiver_language then 1 else 0 end         as is_language_match,
    case when visit_status = 'completed'
          and minutes_late > {{ var('late_threshold_min') }} then 1 else 0 end as is_late,

    -- EVV compliance
    case
        when visit_status <> 'completed'                         then null
        when clock_method in ('app_gps', 'phone_ivr')
         and clock_in is not null and clock_out is not null
         and (clock_method <> 'app_gps'
              or clock_in_distance_m <= {{ var('geofence_radius_m') }}) then 1
        else 0
    end                                                                       as is_evv_compliant,
    case
        when visit_status <> 'completed'                         then null
        when clock_method = 'manual'                             then 'manual_entry'
        when clock_out is null                                   then 'missing_clock_out'
        when clock_method = 'app_gps'
         and clock_in_distance_m > {{ var('geofence_radius_m') }} then 'outside_geofence'
        else 'ok'
    end                                                                       as evv_exception,

    -- Billing: pay for scheduled time at most, only when EVV-verified
    case
        when visit_status = 'completed'
         and clock_method in ('app_gps', 'phone_ivr')
         and worked_minutes is not null
         and (clock_method <> 'app_gps' or clock_in_distance_m <= {{ var('geofence_radius_m') }})
        then case when worked_minutes < scheduled_minutes then worked_minutes else scheduled_minutes end
        else 0
    end                                                                       as billable_minutes,
    caregiver_rate_at_visit,
    round(caregiver_rate_at_visit
          * coalesce(worked_minutes, 0) / 60.0, 2)                           as caregiver_labor_cost
from joined
