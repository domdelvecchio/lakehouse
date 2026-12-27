-- One row per (review_id, order_id). review_id alone is not unique in the source:
-- the same review can be attached to several orders.
select
    review_id,
    order_id,
    cast(review_score as integer)                              as review_score,
    nullif(trim(review_comment_title), '')                     as comment_title,
    nullif(trim(review_comment_message), '')                   as comment_message,
    cast(nullif(review_creation_date, '') as {{ timestamp_type() }})     as created_at,
    cast(nullif(review_answer_timestamp, '') as {{ timestamp_type() }})  as answered_at
from {{ source('bronze', 'order_reviews') }}
