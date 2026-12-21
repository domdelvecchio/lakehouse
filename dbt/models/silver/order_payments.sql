-- One row per payment. An order can be paid in several payments (e.g. card plus voucher).
select
    order_id,
    cast(payment_sequential as integer)     as payment_sequential,
    payment_type,
    cast(payment_installments as integer)   as installments,
    cast(payment_value as decimal(12, 2))   as payment_value
from {{ source('bronze', 'order_payments') }}
