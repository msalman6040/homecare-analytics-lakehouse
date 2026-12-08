{#
  Small cross-database helpers. The project targets DuckDB; the sqlite
  branches let the offline test harness run every model without DuckDB.
#}

{% macro to_ts(col) -%}
  {%- if target.type == 'sqlite' -%} datetime({{ col }})
  {%- else -%} try_cast({{ col }} as timestamp)
  {%- endif -%}
{%- endmacro %}

{% macro to_date(col) -%}
  {%- if target.type == 'sqlite' -%} date({{ col }})
  {%- else -%} try_cast({{ col }} as date)
  {%- endif -%}
{%- endmacro %}

{% macro to_num(col) -%}
  {%- if target.type == 'sqlite' -%} cast({{ col }} as real)
  {%- else -%} try_cast({{ col }} as double)
  {%- endif -%}
{%- endmacro %}

{% macro minutes_between(start_ts, end_ts) -%}
  {%- if target.type == 'sqlite' -%}
    cast(round((julianday({{ end_ts }}) - julianday({{ start_ts }})) * 1440) as integer)
  {%- else -%}
    date_diff('minute', {{ start_ts }}, {{ end_ts }})
  {%- endif -%}
{%- endmacro %}

{#- Monday of the week containing the date. -#}
{% macro week_start(col) -%}
  {%- if target.type == 'sqlite' -%} date({{ col }}, '-6 days', 'weekday 1')
  {%- else -%} cast(date_trunc('week', {{ col }}) as date)
  {%- endif -%}
{%- endmacro %}

{#- Great-circle distance in meters between two lat/lon points. -#}
{% macro haversine_m(lat1, lon1, lat2, lon2) -%}
  (2 * 6371000 * asin(sqrt(
      power(sin(radians({{ lat2 }} - {{ lat1 }}) / 2), 2)
    + cos(radians({{ lat1 }})) * cos(radians({{ lat2 }}))
    * power(sin(radians({{ lon2 }} - {{ lon1 }}) / 2), 2)
  )))
{%- endmacro %}

{#- Put models in clean schemas (bronze/silver/gold), not <target>_<schema>. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
