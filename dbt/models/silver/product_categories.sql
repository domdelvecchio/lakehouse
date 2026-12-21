-- Portuguese category name to English, completed with the two names Olist does not translate.
select product_category_name as category_name_pt, product_category_name_english as category_name_en
from {{ source('bronze', 'product_category_name_translation') }}
union all
select a.product_category_name, a.product_category_name_english
from {{ ref('category_translation_additions') }} a
where a.product_category_name not in (
    select product_category_name from {{ source('bronze', 'product_category_name_translation') }}
)
