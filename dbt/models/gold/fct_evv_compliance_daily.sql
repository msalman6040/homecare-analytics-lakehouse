-- Grain: one row per service date per caregiver.
-- Powers the coordinator worklist: which aides need EVV coaching today.
select
    service_date,
    caregiver_id,
    count(*)                                                        as scheduled_visits,
    sum(case when visit_status = 'completed' then 1 else 0 end)    as completed_visits,
    sum(case when visit_status = 'missed' then 1 else 0 end)       as missed_visits,
    sum(coalesce(is_evv_compliant, 0))                              as evv_compliant_visits,
    sum(case when is_evv_compliant = 0 then 1 else 0 end)          as evv_exceptions,
    sum(case when evv_exception = 'manual_entry' then 1 else 0 end)       as manual_entries,
    sum(case when evv_exception = 'missing_clock_out' then 1 else 0 end)  as missing_clock_outs,
    sum(case when evv_exception = 'outside_geofence' then 1 else 0 end)   as outside_geofence,
    sum(is_late)                                                    as late_arrivals,
    round(
        1.0 * sum(coalesce(is_evv_compliant, 0))
        / nullif(sum(case when visit_status = 'completed' then 1 else 0 end), 0)
    , 3)                                                            as evv_compliance_rate
from {{ ref('fct_visits') }}
group by service_date, caregiver_id
