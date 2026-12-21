select
    order_id,
    customer_id,
    order_status,
    cast(nullif(order_purchase_timestamp, '')      as timestamp(6)) as purchased_at,
    cast(nullif(order_approved_at, '')             as timestamp(6)) as approved_at,
    cast(nullif(order_delivered_carrier_date, '')  as timestamp(6)) as delivered_to_carrier_at,
    cast(nullif(order_delivered_customer_date, '') as timestamp(6)) as delivered_to_customer_at,
    cast(nullif(order_estimated_delivery_date, '') as timestamp(6)) as estimated_delivery_at
from {{ source('bronze', 'orders') }}
