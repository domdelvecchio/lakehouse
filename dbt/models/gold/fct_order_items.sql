-- One row per order item line, with the order's status and purchase time.
select
    i.order_id,
    i.order_item_id,
    i.product_id,
    i.seller_id,
    o.customer_unique_id,
    o.order_status,
    o.purchased_at,
    o.purchase_date,
    i.shipping_limit_at,
    i.item_price,
    i.freight_value
from {{ ref('order_items') }} i
join {{ ref('fct_orders') }} o on o.order_id = i.order_id
