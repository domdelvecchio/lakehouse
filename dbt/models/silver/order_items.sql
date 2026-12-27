-- One row per item line. order_item_id is the line number within the order (1, 2, ...).
select
    order_id,
    cast(order_item_id as integer)                         as order_item_id,
    product_id,
    seller_id,
    cast(nullif(shipping_limit_date, '') as {{ timestamp_type() }})  as shipping_limit_at,
    cast(price as decimal(12, 2))                          as item_price,
    cast(freight_value as decimal(12, 2))                  as freight_value
from {{ source('bronze', 'order_items') }}
