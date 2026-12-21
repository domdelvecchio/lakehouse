select
    s.seller_id,
    s.zip_code_prefix,
    s.city,
    s.state_code,
    g.region_name,
    geo.latitude,
    geo.longitude
from {{ ref('sellers') }} s
left join {{ ref('dim_geography') }} g on g.state_code = s.state_code
left join {{ ref('geolocation') }} geo on geo.zip_code_prefix = s.zip_code_prefix
