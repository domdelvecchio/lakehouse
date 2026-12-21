-- One row per (review_id, order_id).
select
    r.review_id,
    r.order_id,
    r.review_score,
    r.comment_title,
    r.comment_message,
    r.created_at,
    r.answered_at,
    o.order_status,
    o.purchase_date
from {{ ref('order_reviews') }} r
join {{ ref('fct_orders') }} o on o.order_id = r.order_id
