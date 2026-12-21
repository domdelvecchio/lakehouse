-- One row per payment. Orders can have several payments, and card payments can be split
-- into installments; payment_value is the amount of this payment.
select
    p.order_id,
    p.payment_sequential,
    p.payment_type,
    p.installments,
    p.payment_value,
    o.order_status,
    o.purchase_date
from {{ ref('order_payments') }} p
join {{ ref('fct_orders') }} o on o.order_id = p.order_id
