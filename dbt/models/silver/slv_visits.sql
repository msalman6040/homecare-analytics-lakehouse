{{
  config(
    materialized='incremental',
    unique_key='visit_id',
    incremental_strategy='delete+insert',
    on_schema_change='append_new_columns'
  )
}}

-- Silver: one clean row per visit.
--   * dedupes repeated rows in the extract (latest update wins)
--   * incremental: only reprocesses batches loaded since the last run, and the
--     delete+insert on visit_id makes reruns and backfills safe (idempotent)

with source as (

    select * from {{ ref('brz_visits') }}
    {% if is_incremental() %}
    -- ">=" re-reads the last batch on purpose: loads can share a timestamp, and
    -- delete+insert on visit_id makes re-reading harmless.
    where _loaded_at >= (select max(_loaded_at) from {{ this }})
    {% endif %}

),

deduped as (

    select
        *,
        row_number() over (
            partition by visit_id
            order by updated_at desc, _loaded_at desc
        ) as _rn
    from source

)

select
    visit_id,
    client_id,
    caregiver_id,
    service_date,
    scheduled_start,
    scheduled_end,
    visit_status,
    clock_in,
    clock_out,
    clock_method,
    clock_in_lat,
    clock_in_lon,
    {{ minutes_between('scheduled_start', 'scheduled_end') }}   as scheduled_minutes,
    case when clock_in is not null and clock_out is not null
         then {{ minutes_between('clock_in', 'clock_out') }} end as worked_minutes,
    case when clock_in is not null
         then {{ minutes_between('scheduled_start', 'clock_in') }} end as minutes_late,
    updated_at,
    _batch_id,
    _loaded_at
from deduped
where _rn = 1
