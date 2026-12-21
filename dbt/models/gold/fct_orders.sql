-- One row per order, every status. Facts only: amounts are kept separate and named for
-- what they are (item prices, freight, payments), and no business definition such as
-- revenue, late delivery or repeat customer is applied here. Those live in the metrics
-- layer and the ontology.
with items as (
    select order_id, count(*) as items_count, sum(item_price) as item_price_total, sum(freight_value) as freight_total
    from {{ ref('order_items') }} group by order_id
),
payments as (
    select order_id, count(*) as payments_count, sum(payment_value) as payment_total
    from {{ ref('order_payments') }} group by order_id
),
reviews as (
    select order_id, count(*) as reviews_count, avg(cast(review_score as double)) as review_score_avg
    from {{ ref('order_reviews') }} group by order_id
)
select
    o.order_id,
    o.customer_id,
    c.customer_unique_id,
    o.order_status,
    o.purchased_at,
    cast(o.purchased_at as date)                 as purchase_date,
    o.approved_at,
    o.delivered_to_carrier_at,
    o.delivered_to_customer_at,
    o.estimated_delivery_at,
    c.state_code                                 as customer_state_code,
    coalesce(i.items_count, 0)                   as items_count,
    coalesce(i.item_price_total, 0)              as item_price_total,
    coalesce(i.freight_total, 0)                 as freight_total,
    coalesce(p.payments_count, 0)                as payments_count,
    coalesce(p.payment_total, 0)                 as payment_total,
    coalesce(r.reviews_count, 0)                 as reviews_count,
    r.review_score_avg
from {{ ref('orders') }} o
join {{ ref('customers') }} c on c.customer_id = o.customer_id
left join items i on i.order_id = o.order_id
left join payments p on p.order_id = o.order_id
left join reviews r on r.order_id = o.order_id
