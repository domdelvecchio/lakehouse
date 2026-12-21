-- One row per zip code prefix (the source has ~1M rows for ~19k prefixes).
-- Coordinates are averaged; the state is the most frequent one for the prefix.
-- City names in this source are unreliable (encoding damage), so none is kept here:
-- customers and sellers carry their own city.
with typed as (
    select
        geolocation_zip_code_prefix          as zip_code_prefix,
        cast(geolocation_lat as double)      as latitude,
        cast(geolocation_lng as double)      as longitude,
        upper(trim(geolocation_state))       as state_code
    from {{ source('bronze', 'geolocation') }}
),
state_rank as (
    select zip_code_prefix, state_code,
           row_number() over (partition by zip_code_prefix order by count(*) desc, state_code) as rn
    from typed
    group by zip_code_prefix, state_code
)
select
    t.zip_code_prefix,
    avg(t.latitude)     as latitude,
    avg(t.longitude)    as longitude,
    max(s.state_code)   as state_code,
    count(*)            as source_rows
from typed t
join state_rank s on s.zip_code_prefix = t.zip_code_prefix and s.rn = 1
group by t.zip_code_prefix
