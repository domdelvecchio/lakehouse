-- One row per person (customer_unique_id), not per customer_id: Olist issues a new
-- customer_id for every order. Location is taken from the person's most recent order.
with orders_by_person as (
    select
        c.customer_unique_id,
        c.zip_code_prefix,
        c.city,
        c.state_code,
        o.purchased_at,
        row_number() over (partition by c.customer_unique_id order by o.purchased_at desc, o.order_id) as recency
    from {{ ref('customers') }} c
    join {{ ref('orders') }} o on o.customer_id = c.customer_id
)
select
    p.customer_unique_id,
    p.zip_code_prefix,
    p.city,
    p.state_code,
    g.region_name,
    geo.latitude,
    geo.longitude,
    f.first_purchased_at,
    f.last_purchased_at
from orders_by_person p
join (
    select customer_unique_id, min(purchased_at) as first_purchased_at, max(purchased_at) as last_purchased_at
    from orders_by_person group by customer_unique_id
) f on f.customer_unique_id = p.customer_unique_id
left join {{ ref('dim_geography') }} g on g.state_code = p.state_code
left join {{ ref('geolocation') }} geo on geo.zip_code_prefix = p.zip_code_prefix
where p.recency = 1
