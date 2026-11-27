select
  order_date,
  region,
  category,
  count(*) as order_count,
  sum(case when status = 'completed' then 1 else 0 end) as completed_orders,
  round(sum(case when status = 'completed' then net_revenue else 0 end)::numeric, 2) as completed_revenue
from {{ ref('stg_orders') }}
group by 1,2,3
