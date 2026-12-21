select
    seller_id,
    seller_zip_code_prefix              as zip_code_prefix,   -- text: keeps leading zeros
    nullif(trim(seller_city), '')       as city,
    upper(trim(seller_state))           as state_code
from {{ source('bronze', 'sellers') }}
