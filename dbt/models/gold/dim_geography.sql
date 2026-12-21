-- State to macro-region. Cities stay attributes of customers and sellers (source city names are noisy).
select state_code, state_name, region_name
from {{ ref('brazil_states') }}
