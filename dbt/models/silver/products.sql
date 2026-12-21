-- Source column names misspell "length" as "lenght"; fixed here.
select
    p.product_id,
    nullif(p.product_category_name, '')                    as category_name_pt,
    c.category_name_en,
    cast(nullif(p.product_name_lenght, '') as integer)        as name_length,
    cast(nullif(p.product_description_lenght, '') as integer) as description_length,
    cast(nullif(p.product_photos_qty, '') as integer)         as photos_qty,
    cast(nullif(p.product_weight_g, '') as integer)           as weight_g,
    cast(nullif(p.product_length_cm, '') as integer)          as length_cm,
    cast(nullif(p.product_height_cm, '') as integer)          as height_cm,
    cast(nullif(p.product_width_cm, '') as integer)           as width_cm
from {{ source('bronze', 'products') }} p
left join {{ ref('product_categories') }} c
    on c.category_name_pt = p.product_category_name
