-- One row per purchase date. Each amount is given for all orders and for delivered orders
-- only, under explicit names; which one counts as "sales" or "revenue" is decided in the
-- metrics layer, not here.
select
    purchase_date,
    count(*)                                                        as orders_placed,
    count_if(order_status = 'delivered')                            as orders_delivered,
    count_if(order_status = 'canceled')                             as orders_canceled,
    sum(items_count)                                                as items_count,
    sum(item_price_total)                                           as item_price_total,
    sum(freight_total)                                              as freight_total,
    sum(payment_total)                                              as payment_total,
    sum(case when order_status = 'delivered' then items_count end)      as items_count_delivered,
    sum(case when order_status = 'delivered' then item_price_total end) as item_price_total_delivered,
    sum(case when order_status = 'delivered' then freight_total end)    as freight_total_delivered,
    sum(case when order_status = 'delivered' then payment_total end)    as payment_total_delivered
from {{ ref('fct_orders') }}
group by purchase_date
