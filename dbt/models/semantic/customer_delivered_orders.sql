-- One row per person (customer_unique_id) with at least one sale (delivered order).
-- Supports the repeat-customer definition: a person with more than one delivered order.
-- The flag is not added in gold on purpose (see docs/IMPLEMENTATION.md, gold is facts only).
select
    customer_unique_id,
    count(*)                 as delivered_orders,
    min(purchase_date)       as first_sale_date,
    max(purchase_date)       as last_sale_date
from {{ ref('fct_orders') }}
where order_status = 'delivered'
group by customer_unique_id
