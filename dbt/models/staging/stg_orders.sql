select
  cast(order_id as bigint) as order_id,
  cast(customer_id as bigint) as customer_id,
  cast(product_id as bigint) as product_id,
  cast(order_date as date) as order_date,
  status,
  channel,
  quantity,
  gross_revenue,
  net_revenue,
  region,
  category
from {{ source('warehouse', 'fact_orders') }}
