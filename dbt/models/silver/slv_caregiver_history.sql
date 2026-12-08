-- SCD Type 2 caregiver history built from the daily extracts.
--
-- Each daily extract is a full snapshot of the caregiver roster. We keep a new
-- version only when a tracked attribute (borough, pay rate, status) changes,
-- with valid_from / valid_to as business dates. Because it is derived purely
-- from raw extracts, the history can be rebuilt exactly during a backfill,
-- unlike a snapshot that depends on when the job happened to run.

with daily as (

    select
        caregiver_id, first_name, last_name, home_borough, primary_language,
        hourly_rate, hire_date, status, extract_date,
        row_number() over (partition by caregiver_id, extract_date order by _loaded_at desc) as _rn
    from {{ ref('brz_caregivers') }}

),

changes as (

    select
        *,
        case
            when lag(home_borough) over w is null then 1
            when lag(home_borough) over w <> home_borough
              or lag(hourly_rate)  over w <> hourly_rate
              or lag(status)       over w <> status then 1
            else 0
        end as is_change
    from daily
    where _rn = 1
    window w as (partition by caregiver_id order by extract_date)

),

versions as (

    select
        caregiver_id, first_name, last_name, home_borough, primary_language,
        hourly_rate, hire_date, status,
        extract_date as valid_from
    from changes
    where is_change = 1

)

select
    caregiver_id || '|' || cast(valid_from as varchar)                      as caregiver_version_key,
    caregiver_id, first_name, last_name, home_borough, primary_language,
    hourly_rate, hire_date, status,
    valid_from,
    lead(valid_from) over (partition by caregiver_id order by valid_from)   as valid_to,
    case when lead(valid_from) over (partition by caregiver_id order by valid_from) is null
         then true else false end                                            as is_current
from versions
