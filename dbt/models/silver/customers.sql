-- One row per customer_id. Note: customer_id is issued per order; the person is customer_unique_id.
select
    customer_id,
    customer_unique_id,
    customer_zip_code_prefix                    as zip_code_prefix,   -- text: keeps leading zeros
    nullif(trim(customer_city), '')             as city,
    upper(trim(customer_state))                 as state_code
from {{ source('bronze', 'customers') }}
